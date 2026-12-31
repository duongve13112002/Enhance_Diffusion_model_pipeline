> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 D5: Linux process containment for managed editor services

## Task brief

- **Task name:** R2-D5 Linux containment.
- **Responsible role:** DevOps / Developer.
- **Task difficulty and assigned model:** moderately hard, high risk (process lifecycle). Tier 2, Codex GPT-6.1 Sol (`gpt-6.1-sol`), launched through the Codex desktop app CLI 0.159.2. Sonnet 5.5 (`sonnet-implementer-high`) is the second tier-2 model if Sol uses its two attempts.
- **Reasoning effort and reason:** high. A missed child process leaves GPU memory or a server resident, which AGENTS.md section 8 forbids.
- **Preloaded skills:** `config-audit`, `handoff-report` (read `.claude/skills/*/SKILL.md` yourself).
- **Objective:** close audit item D5 (`tasks/R2_CAPABILITY_AUDIT_REPORT.md`). Linux `http_gpu_live` qualification of the FLUX.2 and Qwen-Image-2.1 managed services refuses before setup (`flux2_private_http.py:786`, and the matching Qwen path), because the compute worker starts a new session and PID/starttime polling cannot prove it saw a child that forked and reparented between samples (`docs/editors.md:366`). Windows already uses a Job object (`WindowsJob`). Implement equivalent provable ownership on Linux so the refusal can be lifted.
- **Current status:** user decision 105 schedules this inside Plan R2, before P4. Linux live work is reported `not_run`; everything testable runs.
- **What was already done:** `establish_linux_parent_death`, the PID/starttime descendant tracker and process-group accounting exist (`flux2_private_http.py`, `sam3_process_ownership.py`, `editor_process.py`, `resource_envelope.py`). Read them before designing.
- **Scope and affected files:** the managed FLUX and Qwen HTTP runners and qualifiers, the shared ownership helpers, `config.py` if a setting is needed, tests, `docs/editors.md`, `docs/gpu-execution.md`, README Linux lines and implementation notes. Evaluate supported mechanisms and choose with recorded evidence, for example:
  - `prctl(PR_SET_CHILD_SUBREAPER)` on the owning parent, so orphaned descendants reparent to it and stay observable and reapable;
  - a dedicated cgroup v2 leaf with `cgroup.kill` and `cgroup.procs` enumeration, when the host delegates a writable cgroup;
  - `pidfd_open` / `pidfd_send_signal` for race-free signalling.
  Fail closed with a precise setup error when the selected mechanism is unavailable on the host (for example no delegated cgroup); never fall back silently to polling.
- **Expected output:** a Linux ownership implementation that proves every descendant was terminated and reaped (including session-escaping and double-forked children) with bounded escalation; the Linux refusal replaced by that proof; documentation that Linux live GPU qualification is `not_run` until executed on a Linux host.
- **Acceptance criteria:**
  - Linux-only tests using real tiny child processes (no GPU, no model): a worker that calls `setsid`, a double fork, a child that ignores SIGTERM, and parent death all end with zero surviving descendants. They are skip-guarded on Windows and run in the Linux CPU CI job.
  - Platform-neutral unit tests (run on Windows too) cover mechanism selection, the fail-closed setup error and configuration validation with test doubles, labelled as such.
  - Windows Job behavior is unchanged; the existing Windows ownership tests pass.
  - Ruff, mypy and the focused suites pass on Windows. Run the canonical full suite once at the end. Report the Linux tests as `not_run` locally (they run only in CI after the PM pushes).
- **Constraints and security cautions:** no installs, GPU, model or provider calls. Never touch `.secrets`. Do not change OS or security settings on this machine. Temporary files stay under the worktree `.tmp`. Kill only processes your tests started. Do not commit, push, stash or merge.
- **What must not be repeated:** do not re-run the capability audit; do not weaken the Windows Job path; do not claim Linux live qualification.

### Configuration impact

- A containment mechanism selection (for example `auto`, `subreaper`, `cgroup_v2`) and, for cgroup v2, a project-scoped cgroup parent path, if the design needs them: validated in `config.py`, shown in `configs/linux-h200.yaml` and the service examples, with a non-default override and a failure test. Termination grace and kill timeouts reuse the existing validated lifecycle settings; name them in the audit.
- If no new setting is needed, state why in the Configuration audit.

#### Attempt 1 implementation impact (before runtime edits)

This task uses the complete `AGENT_TASK_TEMPLATE.md` structure above. No new
mechanism/path setting is needed: Linux ownership always requires an isolated
subreaper supervisor with a private, non-inherited owner-liveness socket. It is a
safety invariant, with no polling-only fallback and no cgroup filesystem writes.
The supervisor survives caller death and adopts/reaps all orphaned descendants.
Windows Job ownership is unchanged.

Affected operational settings are `LocalEditorSettings.worker_shutdown_seconds`,
`worker_kill_seconds`, `worker_startup_timeout_seconds` (translated to
`EditorProcessConfig.shutdown_seconds`, `kill_seconds`, `startup_timeout_seconds`),
and `HttpQualificationSettings.startup_timeout_seconds` /
`teardown_timeout_seconds` for the FLUX and Qwen HTTP runners. Source of truth is
`src/image_correction/config.py`; existing `configs/dev.yaml`,
`configs/linux-h200.yaml` and managed editor service examples already declare
these values. HTTP teardown uses one total configured bound split equally between
TERM and KILL, rather than two full bounds. No model/provider/device/quality or
artifact-path selection changes. Internal control message limits and Linux ABI
constants are protocol/safety bounds, not deployment choices.

#### Attempt 2 configuration impact (before runtime edits)

The task brief above follows AGENT_TASK_TEMPLATE.md. The existing worker startup,
shutdown and kill fields and route HTTP startup/total teardown fields remain the
only operational settings; schema/source of truth and examples are unchanged.
Startup now includes the guardian handshake inside the batch/startup deadline.
Stop shares one absolute caller deadline across lock, send, receive and wait.
The guardian's initial absolute cleanup window is shutdown + kill; expiry reports
unverified and retains the subreaper indefinitely until ECHILD, rather than
abandoning children. This outstanding-owner behavior is a safety invariant, not a
warm pool or a hidden abandonment timeout. No new model, provider, device, resource,
path, inference, acquisition or concurrency setting is introduced. Bounded reason
codes, fd exclusion, ECHILD and the 3600-second validation ceiling are explicitly
audited protocol/safety constants. Windows branches are preserved.

#### Attempt 3 configuration impact

This brief was supplied by the PM with the Attempt 3 assignment and restates the
template fields. No new operational setting is introduced. The settings affected
by Attempt 3 behavior are the existing lifecycle fields, with unchanged schema and
source of truth (`src/image_correction/config.py`) and unchanged profiles
(`configs/dev.yaml`, `configs/linux-h200.yaml`, the managed FLUX/Qwen service and
HTTP examples):

- `editor.local.worker_startup_timeout_seconds`, `worker_shutdown_seconds` and
  `worker_kill_seconds` (and their `editor.local_services.<id>` forms), translated
  to `EditorProcessConfig.startup_timeout_seconds`, `shutdown_seconds` and
  `kill_seconds`;
- `editor.services.<route>.http_qualification.startup_timeout_seconds` and
  `teardown_timeout_seconds` for the FLUX and Qwen HTTP runners.

Attempt 3 changes how these bounds are consumed (one absolute deadline through
lock, send, receive and the final guardian wait; a pre-launch bound failure is now a
`LinuxLaunchError` with no owner), not their values or defaults. The permanent
unverified latch, the pre-launch reason allow-list, request/reply accounting and the
10 ms retention quantum are protocol or safety invariants, not deployment choices.
No model, provider, device, resource, path, inference, acquisition, concurrency or
warm-pool setting is added or changed. Windows Job paths, `sam3_process_ownership.py`,
`editor_worker.py` and `images_edit_qualification.py` are unchanged.

#### Attempt 4 configuration impact

The PM supplied the Attempt 4 brief (tier 2 attempt 4, the final tier-2 attempt). No new
operational setting is introduced. The existing lifecycle fields keep their schema,
source of truth (`src/image_correction/config.py`) and profiles (`configs/dev.yaml`,
`configs/linux-h200.yaml`, the managed FLUX/Qwen service and HTTP examples):
`editor.local.worker_startup_timeout_seconds`, `worker_shutdown_seconds`,
`worker_kill_seconds` (and their `editor.local_services.<id>` forms) and the HTTP
`startup_timeout_seconds` / `teardown_timeout_seconds`.

Attempt 4 also changes how an existing host GPU sharing profile is consumed:
`editor.local.gpu_sharing` and `editor.local_services.<id>.gpu_sharing` (`mode`,
`lease_directory`, `lease_timeout_seconds`, `host_service_set`, validated by
`GpuSharingSettings` in `config.py`, shown in the managed editor examples). A Linux
guardian now inherits that profile's held lock descriptors, so the existing
`dedicated` conflict and the bounded `host_lease` timeout also apply to a restart that
races a still-reaping guardian. Values, defaults and validation are unchanged. A
service without a `gpu_sharing` profile gets no cross-process exclusion, as before.
The descriptor-count bound (`MAX_INHERITED_DESCRIPTORS`, 100), the reply-kind
accounting and the strict `ids`, `stopping` and `ready` frame schemas are protocol or
safety invariants. No model, provider, device, resource, path, inference, acquisition,
concurrency or warm-pool setting is added or changed. Windows Job paths,
`sam3_process_ownership.py`, `editor_worker.py` and `config.py` are unchanged.

#### Attempt 5 configuration impact

The PM supplied the Attempt 5 brief (tier 3, Claude Opus 5.5, attempt 1 of 3). No new
operational setting is introduced and `config.py` is unchanged. Existing settings whose
consumption changes:

- `editor.local.worker_kill_seconds` (and `editor.local_services.<id>` forms) ->
  `EditorProcessConfig.kill_seconds`, and the HTTP
  `editor.services.<route>.http_qualification.teardown_timeout_seconds` halves: the
  guardian already uses this kill bound for its control socket; it now also bounds a
  nested guardian's lease deposit acknowledgement and its post-ECHILD withdrawal, and
  `LinuxOwnedProcess.poll()` now takes its lock within the same bound. Values, schema
  and profiles (`configs/dev.yaml`, `configs/linux-h200.yaml`, the managed FLUX/Qwen
  service and HTTP examples) are unchanged.
- `editor.local.gpu_sharing.lease_directory` / `editor.local_services.<id>.gpu_sharing`
  and `knowledge.embedding.gpu_sharing` (validated by `GpuSharingSettings`): on Linux the
  manager now refuses a lease directory on a known network filesystem, because `flock`
  ownership is emulated there and the inherited lock would not hold. Field, default and
  profiles are unchanged; this is added validation of an existing value.

New retained literals are protocol- or safety-bound, not deployment choices: the lease
deposit environment name and custody frames, the lowest inheritable descriptor (3, above
the standard streams), the reuse of `MAX_INHERITED_DESCRIPTORS` as the custody bound,
the known-network-filesystem type list, and the `lease_custody` spawn keyword, which is
code-level wiring (the two HTTP runners pass `True`; editor compute guardians keep the
default `False`). No model, provider, device, resource, path, inference, acquisition,
concurrency or warm-pool setting is added or changed. Windows Job paths,
`sam3_process_ownership.py` and `editor_worker.py` stay unchanged.

#### Attempt 6 configuration impact

The PM supplied the Attempt 6 brief (tier 3, Claude Opus 5.5, attempt 2 of 3; overall
attempt 6) to close the GPT-6.1 Sol Attempt 5 review findings A5-N1 to A5-N5. No new
operational setting is introduced; `config.py` and every profile stay unchanged.
Existing settings whose consumption changes:

- `editor.local.worker_kill_seconds` (and `editor.local_services.<id>` forms) ->
  `EditorProcessConfig.kill_seconds`, and the HTTP
  `editor.services.<route>.http_qualification.teardown_timeout_seconds` halves: the kill
  bound now is one absolute deadline across the whole lease deposit (the `SCM_RIGHTS`
  send, its bounded retries and the `held` acknowledgement) and one absolute deadline
  across the withdrawal send and its `released` reply. Values, schema and profiles
  (`configs/dev.yaml`, `configs/linux-h200.yaml`, managed FLUX/Qwen service and HTTP
  examples) are unchanged.
- `editor.local.gpu_sharing` / `editor.local_services.<id>.gpu_sharing`: unchanged
  values; the custody root's handling of malformed deposits, its pacing and the
  pre-launch abandonment check change behaviour only.

New retained literals are protocol- or safety-bound: the JSON nesting bound for private
control and custody frames, the new bounded pre-launch reason `launch_abandoned`, the
Linux `MSG_DONTWAIT` send flag, and the custody service bound of one message per
readable custody socket per reaper tick (reusing `REAPER_POLL_SECONDS` as the minimum
tick). No model, provider, device, resource, path, inference, acquisition, concurrency
or warm-pool setting is added or changed. Windows Job paths,
`sam3_process_ownership.py` and `editor_worker.py` stay unchanged.

#### Attempt 7 configuration impact

The PM supplied the Attempt 7 brief (tier 3, Claude Opus 5.5, attempt 3 of 3, the final
tier-3 attempt; narrow fix) for the GPT-6.1 Sol Attempt 6 review findings A6-N1 (P2)
and A6-N2 (P3). No setting is added or changed, and `config.py` and every profile stay
unchanged. The existing kill bound (`editor.local.worker_kill_seconds` and its
`editor.local_services.<id>` forms -> `EditorProcessConfig.kill_seconds`, and the HTTP
`teardown_timeout_seconds` halves) now actually bounds the deposit send. The send calls
`sendmsg` directly with the per-call `MSG_DONTWAIT` flag, because CPython 3.12's
`socket.send_fds` drops its `flags` argument. Retained literals: the `SOL_SOCKET` /
`SCM_RIGHTS` ancillary level and type and the `"i"` (C int) descriptor array type, all
protocol-bound. `MSG_DONTWAIT` stays safety-bound. The Linux-only test's
subprocess hard timeout is test-only. N050's control-frame cap wording is corrected to
the existing 128 KiB `MAX_CONTROL_BYTES`.

## Completion report

**Attempt 7 (Claude Opus 5.5, `opus-implementer-high`, tier 3 attempt 3 of 3, the final tier-3 attempt, overall attempt 7, effort high; narrow fix) corrections are complete; acceptance remains BLOCKED.** The 27 Attempt 6 hashes were verified before editing (`.tmp/a7/keep-a6.py`: 27 files, 0 mismatches) and that manifest is kept as `.tmp/review/candidate-manifest-a6.json`. Only A6-N1 and A6-N2 were changed. The native Windows launcher test still fails only because the worktree has no `.venv`. Linux real-process execution and Ubuntu CI remain `not_run`.

**What changed, per finding**

- **A6-N1 (P2, `MSG_DONTWAIT` never reached `sendmsg`).** The installed CPython 3.12.10 `Lib/socket.py` `send_fds(sock, buffers, fds, flags=0, address=None)` calls `sock.sendmsg(buffers, [(SOL_SOCKET, SCM_RIGHTS, array("i", fds))])` without `flags` or `address`; this was read directly. `_send_fds` in `linux_process_ownership.py` now builds the same ancillary data and calls `sock.sendmsg([data], ancillary, socket.MSG_DONTWAIT)` itself. The `_send_fds_until` absolute-deadline retry on `BlockingIOError` and the short-send refusal are unchanged. Other call sites checked: `socket.recv_fds` also drops `flags`, but `_recv_fds` passes none and reads only after `select` reports the root endpoint readable, with `MSG_CTRUNC` returned in the message flags; its docstring now says so. The withdrawal and acknowledgement use `sendall`/`recv` with socket timeouts on private session sockets, not these wrappers. Tests:
  - The stub test is replaced by `test_custody_send_passes_msg_dontwait_to_sendmsg_itself_mock`. It spies on the socket object's own `sendmsg`, asserting the exact buffer, `SCM_RIGHTS` ancillary array, flag and no timeout, and it checks the short-send refusal.
  - `test_installed_send_fds_wrapper_drops_its_flags_argument_mock` compiles the interpreter's own `send_fds` verbatim and shows that it delivers flags 0. Every flag test installs that verbatim wrapper as `socket.send_fds`, so a regression to the wrapper fails.
  - `test_full_queue_through_the_real_send_path_refuses_within_one_deadline_mock` drives `deposit -> _send_fds_until -> _send_fds -> sendmsg` with no project helper replaced. Its double fails if a send arrives without `MSG_DONTWAIT` and raises `EAGAIN` otherwise.
  - `test_linux_full_deposit_queue_refuses_within_the_kill_bound` now runs in an owned child with a 60 s hard timeout. The child fills a real `SOCK_SEQPACKET` queue and spawns a real guardian with a 0.3 s kill bound. It asserts `lease_custody_failed`, a verified never-launched tree, no compute marker, and the shared endpoint still blocking with no timeout.
- **A6-N2 (P3).** N050 now states the frame cap as 128 KiB (`MAX_CONTROL_BYTES = 131_072`).

**Commands and results**

Every command ran from the worktree with `.tmp/a7/env.ps1`: `PYTHONPATH=<worktree>\src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TMP/TEMP/TMPDIR under `.tmp/a7-tmp`, `MYPY_CACHE_DIR=.tmp/mypy-a7` and the canonical read-only interpreter (Python 3.12.10). The import origin was asserted. Every pytest run used `-p no:cacheprovider` and a unique `--basetemp`. Labels: unit/mock_contract on Windows.

| Command / evidence | Actual result |
|---|---|
| `.tmp/a7/keep-a6.py` before editing | 27 files, 0 mismatches, attempt 6; A6 copy kept. |
| Ownership, lease, FLUX, Qwen and hash-scope unit files | **581 passed, 17 skipped, 1 failed**. The failure is the known native launcher test `test_windows_venv_launcher_and_real_child_share_the_owned_job` (`ProjectPathError`, no worktree `.venv`). Not a pass. |
| `test_linux_process_ownership.py` alone | **413 passed, 14 skipped** (Linux real-process cases: `not_run`). |
| `ruff check src tests`; `ruff format --check src tests` | Exit 0 after one unused-variable fix in a new test; 361 files formatted. |
| `flake8 src tests` | Exit 0. |
| `mypy --platform win32 src`; `mypy --platform linux src` | Both pass, 151 source files each. |
| `.tmp/a7/a7-mutants.py --check`, then one full run (`.tmp/a7/a7-mutants-run.log`) | 166 mutants, 0 apply errors; see the mutant table. |
| GPT-6.1 Sol `.tmp/review/sol61-a6-independent-tests.py` (`.tmp/a7/sol61-a6-independent-rerun.log`) | **3 passed** (Attempt 6: 1 failed, 2 passed). The sendmsg-flag test now sees `MSG_DONTWAIT`; the escaped/unicode decoder test covers 4,000 valid cases; the coarse-clock pacing test made 112 paced sleeps and 12 retries. |
| `.tmp/review/a2-platform-check.py` (`.tmp/a7/a7-platform-check.log`) | Windows branch ASTs, `sam3_process_ownership.py`, `editor_worker.py` and the Qwen Job spawn arguments match base `b677008`; AGENTS.md and CLAUDE.md are byte-identical. |

**Mutant and probe table**

| Set | Result |
|---|---|
| Baselines (`BASELINE`, `M00_baseline`) | Passed. |
| Attempt 3 to 6 sets (160 mutants), with `A6_N5_send_blocks` ported to the exact A6 defect (`socket.send_fds(..., MSG_DONTWAIT)`) and `A6_N5_short_send_accepted` ported to the new call | 156 assertion kills, both ported mutants included, now killed by the socket-level `sendmsg` test instead of a stub; the 4 agreed equivalent survivors are unchanged (`SOL_accept_all_wait_errors`, `M02`, `M20`, `M21`), with no new equivalence claim. |
| A7-N1 flag forwarding (5: `sendmsg` without the flag, with `MSG_PEEK` instead, ancillary type not `SCM_RIGHTS`, a descriptor dropped from the array, shared endpoint made non-blocking instead of the per-call flag) | 5 assertion kills. |
| Totals (`.tmp/a7/a7-mutants-bb3dcd48/results.json`) | 167 entries: 161 assertion kills (all 5 new and both ports), 4 agreed equivalents, 2 passing baselines, 0 timeouts, 0 apply errors. |
| Sol A6 independent tests | 3 passed; see above. |

**Configuration audit**

No setting is added or changed; `config.py` and every profile are unchanged. Sources of truth remain `config.py` (`LocalEditorSettings`, `HttpQualificationSettings`, `GpuSharingSettings`) and the managed profiles. Every Attempt 6 row in the superseded report below still applies, except its `MSG_DONTWAIT` row, which this table replaces.

| Value / behavior | Configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Kill bound now actually bounds the deposit send (no blocking `sendmsg` before the deadline check) | Existing `editor.local.worker_kill_seconds` / `editor.local_services.<id>` -> `EditorProcessConfig.kill_seconds`; HTTP `teardown_timeout_seconds` halves | Existing `config.py` lifecycle validation and the guardian's finite-positive bound check | `configs/dev.yaml`, `configs/linux-h200.yaml`, managed FLUX/Qwen service and HTTP examples | `test_full_queue_through_the_real_send_path_refuses_within_one_deadline_mock` (0.05 s); `test_linux_full_deposit_queue_refuses_within_the_kill_bound` (0.3 s, Linux CI, `not_run`) | configurable |
| Per-call `MSG_DONTWAIT` passed to `sock.sendmsg` itself; the shared upward endpoint keeps its blocking mode | None; shared open file description | `_send_fds` | N050 | `test_custody_send_passes_msg_dontwait_to_sendmsg_itself_mock`, `test_full_queue_through_the_real_send_path_refuses_within_one_deadline_mock`, `test_installed_send_fds_wrapper_drops_its_flags_argument_mock`; Linux owned-child test asserts no timeout and blocking mode (`not_run`) | safety-bound |
| `SOL_SOCKET` / `SCM_RIGHTS` ancillary level and type; `"i"` (C int) descriptor array | None; Linux `sendmsg` ABI | `_send_fds` | N050 | `test_custody_send_passes_msg_dontwait_to_sendmsg_itself_mock` (exact ancillary tuple and array) | protocol-bound |
| Short-send refusal | None; one deposit is one complete frame | `_send_fds` | N050 | `test_custody_send_passes_msg_dontwait_to_sendmsg_itself_mock` (3 of 31 bytes refused) | safety-bound |
| `recv_fds` without flags, after `select` readiness | None; unchanged behaviour, documented | `_recv_fds`, `_deposit_count` (`MSG_CTRUNC`) | N050 | `test_custody_refuses_a_bad_deposit_and_closes_every_received_descriptor_mock[truncated]`; `test_linux_custody_root_refuses_malformed_deposits_without_leaking_descriptors` (Linux CI, `not_run`) | protocol-bound |
| Frame cap wording (`MAX_CONTROL_BYTES = 131_072`, value unchanged) | None; bounded parser limit | `_receive`, `_supervise` | N050 corrected to 128 KiB | Existing handshake-oversize tests; `test_deep_frame_before_a_queued_done_latches_with_the_peer_open_mock` asserts the 40 KB frame is under the cap | protocol-bound |
| Hash-scoped source `linux_process_ownership.py` (bytes changed again) | Existing affected scopes | Exact import-closure equality | Existing evidence contracts | `test_evidence_hash_scopes.py` passes in the focused run; the file was already in the stale scopes, so the STATUS stale list is unchanged | artifact-bound |
| Owned-child hard timeout (60 s), its 5 s elapsed bound and the 0.3 s fixture kill bound; `SendmsgSpy` and the verbatim stdlib wrapper | Tests only | No kernel execution claimed from mocks | Project-local synthetic fixtures | Linux cases reported `not_run` | test-only |

**not_run:** full suite (prohibited here); Linux real-process execution, including the owned full-queue guardian test and every earlier skip-guarded Linux case, and Ubuntu CI; GPU, model, provider, cloud, network and install work; live qualifications; visual quality; performance; physical multi-GPU; the complete durable-registry dependency census. The native Windows launcher test and the `.venv`-dependent editor-process cases are blocked, not passed.

**Git delivery:** branch `codex/d5-linux-containment-20261001`, HEAD unchanged at `b677008c940ce79e317f805a6d6a028e09b1c552`. No commit, push, stash or merge. `.tmp/review/candidate-manifest.json` is refrozen with SHA-256 for the same 27 candidate files. No server, worker, guardian or GPU allocation was left running.

**Current status:** BLOCKED for OS acceptance. The Attempt 7 source candidate is ready for fresh independent review (GPT-6.1 Sol cross-family plus a fresh Opus 5.5 for this high-risk lifecycle work), not release. Tier 3 is exhausted; a further defect escalates to tier 4 (GPT-6 Astra and Claude Fable 5.1).

**What was already done:** A6-N1 and A6-N2 are corrected; every A5 and earlier finding was already accepted by the Attempt 6 review. The deposit send calls `sendmsg` with `MSG_DONTWAIT` itself, socket-level tests replace the stub test, and the Linux full-queue test runs in an owned child with a hard timeout. Focused suites, static gates, the A7 mutant harness and the Sol A6 independent tests are recorded. The 27-file freeze is refrozen; the A6 manifest is kept as `.tmp/review/candidate-manifest-a6.json`.

**What the next agent must do:** verify the freeze in `.tmp/review/candidate-manifest.json`; run the PM-managed fresh Sol 6.1 and Opus 5.5 reviews; resolve the approved native launcher arrangement; run Ubuntu CPU CI with every skip-guarded Linux case, including the owned full-queue guardian test, the real `SCM_RIGHTS` refusal test and the delayed-`held` abandonment test; inventory remaining downstream registry bindings and obtain separately authorized fresh qualifications before adoption.

**What must not be repeated:** do not call `socket.send_fds` or `socket.recv_fds` with flags you need (both drop them); do not prove a flag by stubbing the wrapper that drops it; do not run a potentially blocking kernel-queue test without an owned, hard-timed child; do not change the shared upward endpoint's blocking mode; do not rerun the full suite here; do not weaken any Attempt 1-6 fix (bounded decoding, latching, custody refusals, abandonment recheck, absolute pacing and deadlines, release only after ECHILD); do not call mocks Linux proof, link a `.venv` into the worktree, inspect credentials, install or duplicate environments, use GPUs/providers or publish from this worktree.


## Handoff

**Current status:** BLOCKED for OS acceptance. The Attempt 7 source candidate is ready for fresh independent review (GPT-6.1 Sol cross-family plus a fresh Opus 5.5 for this high-risk lifecycle work), not release. Tier 3 is exhausted; a further defect escalates to tier 4 (GPT-6 Astra and Claude Fable 5.1).

**What was already done:** A6-N1 and A6-N2 are corrected; every A5 and earlier finding was already accepted by the Attempt 6 review. The deposit send calls `sendmsg` with `MSG_DONTWAIT` itself, socket-level tests replace the stub test, and the Linux full-queue test runs in an owned child with a hard timeout. Focused suites, static gates, the A7 mutant harness and the Sol A6 independent tests are recorded. The 27-file freeze is refrozen; the A6 manifest is kept as `.tmp/review/candidate-manifest-a6.json`.

**What the next agent must do:** verify the freeze in `.tmp/review/candidate-manifest.json`; run the PM-managed fresh Sol 6.1 and Opus 5.5 reviews; resolve the approved native launcher arrangement; run Ubuntu CPU CI with every skip-guarded Linux case, including the owned full-queue guardian test, the real `SCM_RIGHTS` refusal test and the delayed-`held` abandonment test; inventory remaining downstream registry bindings and obtain separately authorized fresh qualifications before adoption.

**What must not be repeated:** do not call `socket.send_fds` or `socket.recv_fds` with flags you need (both drop them); do not prove a flag by stubbing the wrapper that drops it; do not run a potentially blocking kernel-queue test without an owned, hard-timed child; do not change the shared upward endpoint's blocking mode; do not rerun the full suite here; do not weaken any Attempt 1-6 fix (bounded decoding, latching, custody refusals, abandonment recheck, absolute pacing and deadlines, release only after ECHILD); do not call mocks Linux proof, link a `.venv` into the worktree, inspect credentials, install or duplicate environments, use GPUs/providers or publish from this worktree.


## Historical Attempt 6 completion report (superseded)

Superseded by Attempt 7. Its `MSG_DONTWAIT` claims were wrong: CPython's `socket.send_fds` dropped the flag, and the cited flag test checked a stub (A6-N1).

**Attempt 6 (Claude Opus 5.5, `opus-implementer-high`, tier 3 attempt 2 of 3, overall attempt 6, effort high) corrections are complete; acceptance remains BLOCKED.** The 27 Attempt 5 hashes were verified before editing (`.tmp/a6/verify-freeze.py`: 27 files, 0 mismatches) and that manifest is kept as `.tmp/review/candidate-manifest-a5.json`. The source candidate is ready for fresh independent review. The native Windows launcher test still fails only because the worktree has no `.venv` (`ProjectPathError`). Linux real-process execution and Ubuntu CI remain `not_run`.

**What changed, per finding** (all runtime changes are in `src/image_correction/linux_process_ownership.py`)

- **A5-N1 (P1, decoder failure bypassed the parent latch).** New `_decode_frame` refuses JSON nesting deeper than `MAX_FRAME_NESTING = 2` before calling `json.loads`. The deepest valid frame, `{"kind":"ids","ids":[...]}`, has depth 2. The structural scan ignores brackets inside strings and after escapes. `_receive` now decodes inside the latching handler. Any `Exception` latches as "malformed". A `ProcessOwnershipError` latches even if `_classify` did not latch it. An interrupt latches and re-raises. The guardian uses the same bounded decoder for caller commands, `--argv` (which must be a list) and `--lease-fds`. Tests: a deep frame followed by `done` with the peer open, for every first proof method, then every method twice and `close`; recursion, memory and runtime decoder failures; protocol-error and interrupt latching; the spawn-to-adapter boundary with the guardian end left open; deep command, argv and lease-fds refusal without decoding.
- **A5-N2 (P1, custody decoder failure leaked descriptors and escaped cleanup, retention and `main`).** The custody root never JSON-decodes depositor input. A deposit must match the exact bytes `{"kind":"deposit","leases":N}\n` (`DEPOSIT_FRAME.fullmatch`, N from 1 to 999, then the 100-descriptor bound). `_accept` refuses on any `Exception` and closes every received descriptor. It records a deposit as held before acknowledging it and removes the entry if the `held` send fails. A failed endpoint receive stops further deposits but keeps held deposits. `_session_event` orphans the deposit on any receive failure. `_pause` absorbs any custody failure and still sleeps the quantum. The cleanup handler that leads to retained ownership catches every `Exception`. Tests: repeated malformed deposits (deep, garbage, deep frame, count mismatch) with real descriptors, all closed, the held deposit kept and the endpoint still accepting; failures of every type at receive, count, adopt, lease check, `held` send and session receive; `_pause` with a failing custody; and `main` -> supervision -> cleanup -> retention under a flood of deep deposits, where the held lease stays open until ECHILD, SIGKILL and reaping continue, and `main` returns 1 only after ECHILD. A Linux-only real `SCM_RIGHTS` test counts `/proc/self/fd`.
- **A5-N3 (P1, launch after caller abandonment).** After the custody deposit and before `Popen`, `_supervise` checks for a pending SIGTERM/SIGINT and probes the caller for EOF (`_caller_closed`; a failed probe counts as closed). Either case raises the new pre-launch reason `launch_abandoned`. `main` reports it, proves ECHILD of the never-launched tree, then releases custody, sends `done` and exits 0 only if the refusal was delivered. Tests: caller EOF and SIGTERM during the acknowledgement wait through `main` and the real supervisor (no `Popen`, retain before release, the caller's `LinuxOwnedProcess.wait()` certifies the empty tree); probe cases (open, data, EOF, closed socket); allow-list membership; a Linux-only end-to-end test with a 5 s delayed `held` and a 3 s startup timeout, where the compute marker file must not exist.
- **A5-N4 (P2, custody traffic removed pacing).** `_LeaseCustody.pause` serves at most one message per readable socket, then sleeps until an absolute deadline of one quantum. `_supervise` sets an absolute tick at the start of each iteration. Custody-only traffic then waits on the caller alone for the rest of the tick and is never read as a command. Tests: 50 retention ticks against a continuously readable endpoint through the real custody pause give 50 receives, 50 quantum sleeps and 50 quanta of clock time; supervision waits equal the tick minus the servicing time.
- **A5-N5 (P2, unbounded send and a fresh acknowledgement budget).** `_send_fds` passes the per-call `MSG_DONTWAIT` flag and refuses a short send. The shared upward endpoint's open file description keeps its blocking mode. `_send_fds_until` retries a full queue at the reaper quantum until one absolute deadline. The acknowledgement read gets only the remaining time, and the withdrawal send and reply share one deadline. Every deposit failure gives `lease_custody_failed`. Tests: full queue (bounded retries, no ack read, no timeout set on the upward endpoint), delayed send of 0.06 s against 0.01 s, of 0.2 s against 0.29 s (ack timeout about 0.09 s) and of 0.3 s against 0.29 s (refused), the `MSG_DONTWAIT` flag and short-send refusal, and the withdrawal deadline. A Linux-only test fills a real queue.
- **P3 audit rows.** The lease-directory row is split into the configurable value and the safety-bound locality check. The descriptor-floor row is reclassified as safety-bound. Every row below has exactly one classification.

Rejected alternatives: catching only `RecursionError` (other decoder failures would still escape); raising the recursion limit (moves the threshold and a deep frame still costs CPU); a socket timeout on the upward endpoint (it would set `O_NONBLOCK` on the description shared by other guardians); a `select` for writability before the send (another pacing path, and `select` is not a pacing primitive).

**Commands and results**

Every command ran from the worktree with `.tmp/a6/env.ps1`: `PYTHONPATH=<worktree>\src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TMP/TEMP/TMPDIR under `.tmp/a6-tmp`, `MYPY_CACHE_DIR=.tmp/mypy-a6` and the canonical read-only interpreter (Python 3.12.10). The import origin was asserted as the worktree `src`. Every pytest run used `-p no:cacheprovider` and a unique `--basetemp` under `.tmp/`. Labels: unit/mock_contract on Windows, using real socket pairs and descriptors where marked, with the Linux constants patched.

| Command / evidence | Actual result |
|---|---|
| `.tmp/a6/verify-freeze.py --keep-a5` before editing | 27 files, 0 mismatches, attempt 5; A5 copy kept. |
| Ownership, lease, FLUX, Qwen and hash-scope unit files | **578 passed, 17 skipped, 1 failed**. The failure is the known native launcher test `test_windows_venv_launcher_and_real_child_share_the_owned_job` (`ProjectPathError`, no worktree `.venv`). Not a pass. |
| `test_linux_process_ownership.py` alone (final) | **411 passed, 14 skipped** (Linux real-process cases: `not_run`). |
| `ruff check src tests`; `ruff format --check src tests` | Exit 0; 361 files formatted. |
| `flake8 src tests` | Exit 0. |
| `mypy --platform win32 src`; `mypy --platform linux src` | Both pass, 151 source files each (after widening `_decode_frame` to accept `bytearray`). |
| `.tmp/a6/a6-mutants.py --check`, then one full run (`.tmp/a6/a6-mutants-run.log`) | 161 mutants, 0 apply errors; see the mutant table. |
| `.tmp/a6/sol61-rerun.py` (`.tmp/a6/sol61-rerun.json`) | GPT-6.1 Sol's three A5 probe files, each probe or stage in its own subprocess with a 20 s timeout; see the probe table. |
| `.tmp/a5/a5-probes.py` (`.tmp/a6/a5-probes-rerun.log`) | All 7 verdicts `FAILS_CLOSED`. |
| `.tmp/review/a2-platform-check.py` (`.tmp/a6/a6-platform-check.log`) | Windows branch ASTs, `sam3_process_ownership.py`, `editor_worker.py` and the Qwen Job spawn arguments match base `b677008`; AGENTS.md and CLAUDE.md are byte-identical. |

Development issues corrected before the final run: an exact float assertion became `pytest.approx` because the acknowledgement timeout is now derived from a deadline. Six existing tests changed for the new pre-launch caller probe and the remaining-quantum sleep. A test file was missing `import contextlib`. A 40 KB parametrized frame needed a short test id. The argv test's decoder guard had to let the default `"[]"` leases decode. This task file's working copy was CRLF although `.gitattributes` sets `*.md text eol=lf`; it is now written as LF, which is the content Git already stores (`tasks/STATUS.md` is still CRLF in the working copy and was not edited).

**Mutant and probe table**

| Set | Result |
|---|---|
| Baselines (`BASELINE`, `M00_baseline`) | Passed. |
| Attempt 3 and 4 sets (75) and Attempt 5 set (44), with four anchors ported to the moved Attempt 6 lines (`A5_N2_classification_exception_unlatched`, `A5_N1_root_releases_held_on_endpoint_eof`, `A5_N3_cleanup_failure_not_recorded`, `A5_N1_supervise_reads_custody_as_command`) | 115 assertion kills; the 4 agreed equivalent survivors are unchanged (`SOL_accept_all_wait_errors`, `M02`, `M20`, `M21`), with no new equivalence claim. |
| A6-N1 decoding (14: nesting unbounded, depth unchecked, depth never decremented, strings ignored, string never closes, escapes ignored, escape never cleared, decoder failure caught only as `ValueError`/`TypeError`/`KeyError`, unlatched protocol error, unlatched interrupt, command decoded with `json.loads`, argv decoded with `json.loads`, argv type unchecked, lease fds decoded with `json.loads`) | 14 assertion kills. |
| A6-N2 custody refusals (8: refusal catches only `OSError`/`ValueError`, receive failure escapes, session failure escapes, failed `held` send leaves a stale held entry, pause failure escapes, pause failure skips the quantum, cleanup handler narrowed, deposit `match` instead of `fullmatch`) | 8 assertion kills. |
| A6-N3 abandonment (6: no recheck, EOF not rechecked, stop not rechecked, probe error permits launch, probe data counted as EOF, `launch_abandoned` not pre-launch) | 6 assertion kills. |
| A6-N4 pacing (3: custody pause sleeps no remainder, supervision tick shortened, tick not absolute) | 3 assertion kills. |
| A6-N5 deadlines (10: send blocks without `MSG_DONTWAIT`, short send accepted, full queue unbounded, full queue spins, full queue not retried, fresh acknowledgement budget, send ignores the deadline, unbounded withdrawal send, fresh withdrawal reply budget, expired deadline accepted) | 10 assertion kills. |
| Totals (`.tmp/a6/a6-mutants-fcf20adc/results.json`) | 162 entries: 156 assertion kills (all 41 new), 4 agreed equivalents, 2 passing baselines, 0 timeouts, 0 apply errors. |
| Sol `sol61-a5-parent-recursion-probe.py` (unchanged) | Now `LinuxLaunchError` "cleanup is unverified after: control frame is malformed"; `exception_cleanup_verified: false`, adapter unhealthy and not verified, the adapter retains the latched owner. In A5 it reported a verified, healthy adapter. |
| Sol `sol61-a5-main-recursion-probe.py` (unchanged) | No escape: still supervising, refusing each deep deposit, when its 20 s timeout expired (its `_reap` double never reports ECHILD). In A5 `RecursionError` escaped `main`. Bounded variant (worker exits after 50 ticks, ECHILD after 100 reaps): `main` returns 1; 97 deep deposits refused, 49 SIGKILLs during retention, then `ECHILD` and `done`; the root endpoint is closed only after ECHILD. |
| Sol independent probe `caller_eof_during_deposit` | `LinuxSetupError` `launch_abandoned`; `worker_launched: false` (A5: launched, exit 0). |
| Sol independent probe `deep_deposit_breaks_retention` (unchanged) | No escape: still retaining at the 20 s timeout (A5: `RecursionError` escaped retention). Bounded variant (ECHILD after 50 reaps): retention continues SIGKILL and reaping to ECHILD, the endpoint is kept, and the refused descriptor is closed. |
| Sol independent probe `ready_custody_removes_pacing` | 10,000 iterations now sleep 99.99 s in total against a 100 s requirement (A5: 0 sleeps). One tick needed no sleep because the coarse Windows monotonic clock had already advanced past the quantum. |
| Sol independent probe `deposit_send_unbounded` | A 0.06 s send against a 0.01 s bound now raises `LinuxSetupError` `lease_custody_failed` (A5: accepted, with a fresh 0.01 s acknowledgement budget). |

**Configuration audit**

No model family/variant/task/format, provider, endpoint, GPU topology, dtype, RAM/VRAM limit, queue/worker/batch capacity, geometry, steps/guidance/strength/seed, acquisition/cache/output directory or warm-pool choice changes. `config.py` and every profile are unchanged. Sources of truth remain `config.py` (`LocalEditorSettings`, `HttpQualificationSettings`, `GpuSharingSettings`) and the managed profiles. Rows marked (A5) carry an unchanged Attempt 5 value forward, corrected where the P3 finding required.

| Value / behavior | Configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Kill bound is one absolute deadline across the deposit send, its retries and the `held` acknowledgement, and across the withdrawal send and reply; it also bounds the `poll()` lock (A5) | Existing `editor.local.worker_kill_seconds` / `editor.local_services.<id>` -> `EditorProcessConfig.kill_seconds`; HTTP `teardown_timeout_seconds` halves | Existing `config.py` lifecycle validation and the guardian's finite-positive bound check | `configs/dev.yaml`, `configs/linux-h200.yaml`, managed FLUX/Qwen service and HTTP examples | `test_deposit_retries_a_full_queue_only_until_its_one_deadline_mock` (0.05 s), `test_deposit_send_delay_consumes_the_acknowledgement_budget_mock` (0.01 s and 0.29 s), `test_withdrawal_send_and_reply_share_one_deadline_mock` (0.29 s), `test_depositor_sends_its_leases_with_a_session_and_waits_for_held_mock`, `test_poll_takes_its_lock_within_the_configured_kill_bound_mock`; `test_linux_full_deposit_queue_refuses_within_the_kill_bound` (0.3 s, Linux CI, `not_run`) | configurable |
| Frame nesting bound `MAX_FRAME_NESTING = 2` | None; depth of the deepest valid private frame | `_decode_frame` before every `json.loads` of peer input, caller commands, `--argv` and `--lease-fds` | N050 | `test_frame_nesting_is_refused_before_the_decoder_runs_mock`, `test_deep_frame_before_a_queued_done_latches_with_the_peer_open_mock`, `test_deep_guardian_command_is_refused_without_reaching_the_decoder_mock`, `test_guardian_main_refuses_deep_or_non_list_arguments_without_decoding_mock` | protocol-bound |
| Every decoding or classification exception latches the owner; every custody exception is refused, orphaned or absorbed | None; fail-closed invariant | `_receive`, `_accept`, `_session_event`, `_pause`, the cleanup handler | N050 | `test_any_decoder_failure_latches_the_owner_permanently_mock`, `test_interrupt_while_classifying_latches_before_it_propagates_mock`, `test_a_protocol_error_from_classification_always_latches_mock`, `test_custody_contains_an_exception_of_any_type_mock`, `test_pause_contains_a_failing_custody_and_still_keeps_its_quantum_mock`, `test_malformed_custody_input_never_unwinds_main_before_echild_mock`, `test_guardian_keeps_ownership_after_unverified_cleanup_mock[RuntimeError]` | safety-bound |
| Exact deposit frame bytes (`DEPOSIT_FRAME`, N from 1 to 999 before the 100-descriptor bound) | None; private custody protocol | `fullmatch` of the whole frame, then the count and descriptor-number checks | N050 | `test_deposit_frames_are_strictly_validated_mock` (concatenated, reordered, spaced, leading zero, deep nesting and earlier cases), `test_repeated_malformed_deposits_are_refused_without_leaks_or_dropped_custody_mock`; `test_linux_custody_root_refuses_malformed_deposits_without_leaking_descriptors` (Linux CI, `not_run`) | protocol-bound |
| Pre-launch reason `launch_abandoned` | None; bounded reason allow-list | `SETUP_REASONS`, `PRELAUNCH_REASONS` | N050 | `test_abandoned_launch_is_a_bounded_prelaunch_refusal_mock`, `test_abandoned_startup_during_the_deposit_wait_never_launches_compute_mock[caller_eof]` and `[sigterm]`, `test_caller_probe_counts_eof_and_probe_failures_as_abandonment_mock`; `test_linux_abandoned_startup_during_the_deposit_wait_never_launches_compute` (Linux CI, `not_run`) | protocol-bound |
| Per-call `MSG_DONTWAIT` on the deposit send; the shared upward endpoint's blocking mode is never changed; short sends refused | None; shared open file description | `_send_fds` | N050 | `test_send_fds_is_non_blocking_per_call_and_refuses_short_sends_mock`, `test_deposit_retries_a_full_queue_only_until_its_one_deadline_mock` (no timeout set on the upward endpoint); Linux full-queue test asserts `gettimeout() is None` (`not_run`) | safety-bound |
| Minimum tick `REAPER_POLL_SECONDS` (0.01 s, unchanged value) for cleanup, retention and supervision; full-queue retry interval; one custody message per readable socket per tick | None; reaper responsiveness and anti-spin bound | `_LeaseCustody.pause` sleeps out an absolute quantum; `_supervise` absolute tick; `_send_fds_until` | N050 | `test_continuously_readable_custody_never_shortens_retention_ticks_mock` (50 ticks), `test_custody_traffic_never_shortens_a_supervision_tick_mock`, `test_custody_pause_services_readable_sockets_and_survives_select_errors_mock` | safety-bound |
| Lease directory value (A5) | Existing `editor.local.gpu_sharing.lease_directory`, `editor.local_services.<id>.gpu_sharing`, `knowledge.embedding.gpu_sharing` | `GpuSharingSettings` unchanged | Managed editor examples, `configs/linux-h200.yaml` (field unchanged) | `test_settings_check_lease_directory_locality_only_on_linux` (a project-local override directory) | configurable |
| Lease-directory locality check on Linux (A5, split from the row above) | None; consequence of `flock` semantics | `require_local_lease_directory` in `gpu_lease_manager_from_settings` | N050, `docs/gpu-execution.md` | `test_lease_directory_on_a_network_filesystem_is_refused`, `test_unverifiable_lease_directory_locality_fails_closed`, `test_mount_lookup_uses_the_longest_containing_mount_point`; `test_linux_project_lease_directory_is_on_a_local_filesystem` (Linux CI, `not_run`) | safety-bound |
| Known network/cluster filesystem type list `_NETWORK_FILESYSTEMS` (A5) | None; fixed refusal list | Exact type string from mountinfo | N050 | `test_lease_directory_on_a_network_filesystem_is_refused` | safety-bound |
| Lowest inheritable descriptor `FIRST_INHERITABLE_DESCRIPTOR = 3` (A5, reclassified) | None; keeps leases off the standard streams that the guardian remaps | `_validated_inherited_descriptors`, `bind_gpu_lease_descriptors`, `_custody_from_arguments` | N050 | `test_spawn_rejects_invalid_inherited_descriptors_before_any_os_effect_mock` (0, 1, 2), `test_editor_adapter_hands_bound_lease_descriptors_to_each_guardian_mock`, `test_guardian_main_refuses_invalid_custody_arguments_before_supervision_mock`; `test_linux_lease_opened_on_a_closed_standard_stream_is_refused` (Linux CI, `not_run`) | safety-bound |
| Lease deposit environment name and custody frames `deposit`, `held`, `withdraw`, `released` (A5) | None; private guardian protocol | Seqpacket endpoint type, exact frame bytes; env name removed before the guardian and worker run | N050 | `test_spawn_passes_the_inherited_deposit_endpoint_and_custody_flag_mock`, `test_spawn_refuses_a_deposit_endpoint_that_is_not_seqpacket_mock`, `test_deposit_frames_are_strictly_validated_mock` | protocol-bound |
| Custody bound reuses `MAX_INHERITED_DESCRIPTORS` (100); deposited descriptors must be regular files; `MSG_CTRUNC` refused (A5) | None; resource and safety bound | `_LeaseCustody._accept`, `_deposit_count` | N050 | `test_custody_refuses_a_bad_deposit_and_closes_every_received_descriptor_mock` | safety-bound |
| `lease_custody` spawn keyword (HTTP runners `True`, editor compute guardians `False`) (A5) | None; code-level wiring of the cleanup-chain root | Boolean keyword; adds `--lease-custody` | N050, `docs/editors.md` | `test_http_runner_records_a_server_that_exits_before_readiness[linux]`, `test_custody_root_offers_its_deposit_endpoint_only_to_the_worker_tree_mock` | protocol-bound |
| Pre-launch reason `lease_custody_failed` (A5) | None; bounded reason allow-list | `SETUP_REASONS`, `PRELAUNCH_REASONS` | N050 | `test_depositor_refuses_to_launch_without_a_held_acknowledgement_mock`, `test_deposit_send_delay_consumes_the_acknowledgement_budget_mock[0.3]` | protocol-bound |
| Guardian exit status 1 after any supervision, cleanup, unexpected pre-launch child or undelivered refusal (A5) | None; failure record required by the caller's exit-0 rule | `_supervise`, `main` | N050, `docs/editors.md` | `test_undelivered_supervision_failure_still_exits_non_zero_after_reaping_mock`, `test_guardian_main_exits_non_zero_when_a_prelaunch_refusal_is_undelivered_mock`, `test_malformed_custody_input_never_unwinds_main_before_echild_mock` | safety-bound |
| Exact frame typing: string `kind`, exact pre-launch refusal and `done` key sets (A5) | None; private guardian protocol | `_classify`, `_accept_done`, `LinuxSetupError` | N050 | `test_non_string_kind_is_diagnosed_and_latched_before_a_queued_done_mock`, `test_prelaunch_refusal_with_a_wrong_or_extra_field_never_certifies_mock`, `test_exact_prelaunch_refusal_followed_by_done_is_a_verified_empty_tree_mock` | protocol-bound |
| Hash-scoped source `linux_process_ownership.py` (bytes changed again) | Existing affected scopes | Exact import-closure equality | Existing evidence contracts | `test_evidence_hash_scopes.py` passes in the focused run; the file was already in the stale editor, HTTP, served and Qwen scopes, so the STATUS stale list is unchanged | artifact-bound |
| Synthetic frames, PIDs, clocks, socket, custody and lease doubles, real Linux fixtures | Tests only | No kernel or live execution claimed from mocks | Project-local synthetic fixtures | Skipped real Linux cases reported `not_run` | test-only |

**not_run:** full suite (prohibited here); Linux real-process execution, including the three new Attempt 6 cases and every earlier skip-guarded Linux case, and Ubuntu CI; GPU, model, provider, cloud, network and install work; Linux and Windows live qualifications; visual quality; performance; physical multi-GPU; the complete durable-registry dependency census. The native Windows launcher test and the `.venv`-dependent editor-process cases are blocked, not passed.

**Git delivery:** branch `codex/d5-linux-containment-20261001`, HEAD unchanged at `b677008c940ce79e317f805a6d6a028e09b1c552`. No commit, push, stash or merge. `.tmp/review/candidate-manifest.json` is refrozen with SHA-256 for the same 27 candidate files. No server, worker, guardian or GPU allocation was left running. The only processes stopped were this attempt's own bounded probe subprocesses, ended by their 20 s timeouts.

**Current status:** BLOCKED for OS acceptance. The Attempt 6 source candidate is ready for fresh independent review (GPT-6.1 Sol cross-family plus a fresh Opus 5.5 for this high-risk lifecycle work), not release. Tier 3 has one attempt left.

**What was already done:** A5-N1 to A5-N5 and the P3 audit rows have source, test and documentation corrections. Every Sol A5 reproduction is a tracked regression test, with real-socket Linux variants skip-guarded. Focused suites, static gates, the extended mutant harness, the Sol probe reruns, the A5 author probes and the platform check are recorded. The configuration audit and the 27-file freeze are complete; the A5 manifest is kept as `.tmp/review/candidate-manifest-a5.json`.

**What the next agent must do:** verify the freeze in `.tmp/review/candidate-manifest.json`; run the PM-managed fresh Sol 6.1 and Opus 5.5 reviews; resolve the approved native launcher arrangement; run Ubuntu CPU CI including every skip-guarded Linux case (nested, real-tree, `--parent-pid`, lease inheritance, closed-stdin, custody seams, nested custody kill, custody restart, mount table, and the three new Attempt 6 cases: real `SCM_RIGHTS` refusal without descriptor leaks, full deposit queue, real abandonment during a delayed `held`); inventory remaining downstream registry bindings and obtain separately authorized fresh qualifications before adoption.

**What must not be repeated:** do not rerun the full suite here; do not decode a peer frame outside the handler that latches or refuses, or catch only expected exception types there; do not JSON-decode custody input; do not treat a `select` timeout as pacing; do not give a later step of one exchange a fresh budget; do not change the blocking mode of the shared upward endpoint; do not launch compute after caller EOF or a stop signal; do not release a lease or custody deposit before the holder's own ECHILD; do not let a later `done` recertify a latched owner; do not restore polling or process-group fallbacks, weaken Windows Jobs or validators, rebind historical evidence, call mocks Linux proof, link a `.venv` into the worktree, inspect credentials, install or duplicate environments, use GPUs/providers or publish from this worktree.


## Attempt 6 handoff (superseded)

**Current status:** BLOCKED for OS acceptance. The Attempt 6 source candidate is ready for fresh independent review (GPT-6.1 Sol cross-family plus a fresh Opus 5.5 for this high-risk lifecycle work), not release. Tier 3 has one attempt left.

**What was already done:** A5-N1 to A5-N5 and the P3 audit rows have source, test and documentation corrections. Every Sol A5 reproduction is a tracked regression test, with real-socket Linux variants skip-guarded. Focused suites, static gates, the extended mutant harness, the Sol probe reruns, the A5 author probes and the platform check are recorded. The configuration audit and the 27-file freeze are complete; the A5 manifest is kept as `.tmp/review/candidate-manifest-a5.json`.

**What the next agent must do:** verify the freeze in `.tmp/review/candidate-manifest.json`; run the PM-managed fresh Sol 6.1 and Opus 5.5 reviews; resolve the approved native launcher arrangement; run Ubuntu CPU CI including every skip-guarded Linux case (nested, real-tree, `--parent-pid`, lease inheritance, closed-stdin, custody seams, nested custody kill, custody restart, mount table, and the three new Attempt 6 cases: real `SCM_RIGHTS` refusal without descriptor leaks, full deposit queue, real abandonment during a delayed `held`); inventory remaining downstream registry bindings and obtain separately authorized fresh qualifications before adoption.

**What must not be repeated:** do not rerun the full suite here; do not decode a peer frame outside the handler that latches or refuses, or catch only expected exception types there; do not JSON-decode custody input; do not treat a `select` timeout as pacing; do not give a later step of one exchange a fresh budget; do not change the blocking mode of the shared upward endpoint; do not launch compute after caller EOF or a stop signal; do not release a lease or custody deposit before the holder's own ECHILD; do not let a later `done` recertify a latched owner; do not restore polling or process-group fallbacks, weaken Windows Jobs or validators, rebind historical evidence, call mocks Linux proof, link a `.venv` into the worktree, inspect credentials, install or duplicate environments, use GPUs/providers or publish from this worktree.


## Historical Attempt 5 completion report (superseded)

**Attempt 5 (Claude Opus 5.5, `opus-implementer-high`, tier 3 attempt 1 of 3, overall attempt 5, effort high) corrections are complete; acceptance remains BLOCKED.** The 27 Attempt 4 hashes were verified before editing. The source candidate is ready for fresh independent review. The native Windows launcher test and 13 `test_editor_process.py` cases still fail only because the worktree has no `.venv` (`ProjectPathError`). Linux real-process execution and Ubuntu CI remain `not_run`.

**What changed, per finding**

- **A4-N1 (P1, nested cleanup released GPU exclusion early): lease custody.** Both HTTP runners (`flux2_private_http.py`, `qwen21_qualification.py`) now spawn their guardian with `lease_custody=True`, which makes it a custody root. Before launching the server, the root creates an AF_UNIX `SOCK_SEQPACKET` pair and passes one end only to the worker tree (`pass_fds`, number in `IMAGE_CORRECTION_LINUX_LEASE_DEPOSIT_FD`). `spawn` validates an inherited endpoint as `SOCK_SEQPACKET`, removes the variable from the guardian environment and passes `--deposit-fd`. A compute guardian with lease descriptors then deposits `SCM_RIGHTS` duplicates plus a fresh session end with the root and launches nothing until it gets `held`; otherwise it refuses with the new pre-launch reason `lease_custody_failed`. After its own ECHILD it sends `withdraw`, and the root closes its copies and answers `released`. If the session gets EOF or garbage, the deposit becomes orphaned and is closed only after the root's own ECHILD (`release_after_echild`), including after retained ownership. The root answers custody traffic in its supervision loop, between cleanup polls and while retaining ownership (`_pause`). A custody-offering guardian inside a custody tree passes the upward endpoint on. The root holds at most `MAX_INHERITED_DESCRIPTORS` deposited descriptors; each must be a regular file; frames are exact; `MSG_CTRUNC` is refused; a refusal closes every received descriptor. Failure direction: an unacknowledged withdrawal over-extends the exclusion and is logged to fd 2; it never shortens it. Tests: native-lock custody root test (a killed depositor's lease stays held until the root's ECHILD), the custody refusal and ordering tests, and four skip-guarded real Linux tests (custody seams, nested guardian killed, withdrawal restart, closed stdin).
- **A4-N2 (P1, malformed frame kinds escaped the latch).** `_classify` checks that `kind` is a string before any comparison or set lookup. `_receive` latches any exception raised by classification as "control frame is malformed". A pre-launch refusal needs exactly `kind`, `reaped` (literal `false`) and `reason`; `done` needs exactly `kind`, `reaped` and `code`. `LinuxSetupError` maps a non-string reason to `guardian_error`. Every malformed frame latches permanently across repeated calls (list, object, number, null and missing kinds, list or object reasons, extra fields, list codes) and through the real spawn and adapter path, which keeps the unverified owner and stays unhealthy.
- **A4-N3 (P2, failure not persisted independent of IPC).** The guardian exits 1 after reaping whenever supervision or cleanup failed, an unexpected child had to be reaped before launch (`_prove_no_children` now returns whether it found none), or a pre-launch refusal could not be delivered (`_report_error` returns delivery). The caller already requires exit 0, so a lost error frame followed by a delivered `done` no longer certifies.
- **A4-N4 (P2) and Opus P3-1 (lease on fd 0-2).** `FIRST_INHERITABLE_DESCRIPTOR = 3`: `spawn`'s descriptor validation and `EditorProcessAdapter.bind_gpu_lease_descriptors` refuse 0, 1 and 2 with a precise message. The guardian re-validates `--lease-fds` and `--deposit-fd` (no standard stream, no control endpoint, no duplicates). A closed-stdin regression runs on Windows with a native child and on Linux (skip-guarded) with a real lease. Refusal rather than `dup` is deliberate: a duplicate is not owned or released by the lease object.
- **Opus P3-2 (lease directory locality).** On Linux `gpu_lease_manager_from_settings` calls `require_local_lease_directory`, which reads `/proc/self/mountinfo`, takes the longest containing mount point (later overmounts win) and refuses known network or cluster filesystem types. An unreadable or malformed table fails closed. Unknown types, including other FUSE types, are not detected; N050 states that the directory must be local.
- **Opus P3-3.** The N050 title now says Attempt 5. A blank line now precedes the Attempt 4 heading. The lease-conflict sentence says neither error names the GPU index or lease path.
- **Sol A4 appendix (untimed poll lock).** `LinuxOwnedProcess.poll()` acquires its lock with a timeout taken from one kill-bound deadline that also covers the terminal proof read.

Rejected alternatives and residual limits are in N050 and `implementation-notes.md`: a runner-level lease, sparing lease holders from SIGKILL, and a durable interlock file were rejected. An externally killed custody root ends its exclusion. An editor service run without an HTTP runner has no custody root, so its compute guardian is the last cleanup owner, as in Attempt 4. A reused foreign descriptor number still passes `spawn`'s open check; the API cannot prove lease identity from a number. The custody root additionally requires regular files.

**Commands and results**

Every command ran from the worktree with `$env:PYTHONPATH="$wt\src"`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TMP/TEMP/TMPDIR under `.tmp/a5-tmp` and `MYPY_CACHE_DIR=.tmp/mypy-a5`, with the canonical read-only interpreter (Python 3.12.10). The import origin was asserted as the worktree `src`. All pytest runs used `-p no:cacheprovider` and a unique `--basetemp` under `.tmp/`. Labels: unit/mock_contract on Windows. The custody tests use real socket pairs and native file locks where marked, with the Linux constants patched.

| Command / evidence | Actual result |
|---|---|
| Ownership, lease, FLUX, Qwen and hash-scope unit files (`.tmp/a5/a5-focused.log`) | **535 passed, 14 skipped, 1 failed**. The failure is the known native launcher test `test_windows_venv_launcher_and_real_child_share_the_owned_job` (`ProjectPathError`, no worktree `.venv`). Not a pass. |
| `test_linux_process_ownership.py` plus `test_gpu_lease.py` | **404 passed, 12 skipped** (Linux real-process and mount-table cases: `not_run`). |
| `test_evidence_hash_scopes.py` | **47 passed**. |
| Consumers: `test_images_edit_served_evidence`, `test_images_edit_endpoint`, `test_editor_concurrency_smoke`, `test_editor_resource_admission`, `test_editor_worker`, `test_sam3_service`, `test_managed_service_server` (`.tmp/a5/a5-consumers.log`) | **147 passed**. |
| `test_editor_process.py`, `test_local_editor.py` (`.tmp/a5/a5-editor.log`) | 25 passed, **13 failed**, all `ProjectPathError: Required project path does not exist.` (no worktree `.venv`); blocked, not passed. |
| `ruff check src tests`; `ruff format --check src tests` | Exit 0; 361 files formatted. |
| `flake8 src tests` | Exit 0 (after one E501 in a new lease test was split). |
| `mypy --platform win32 src`; `mypy --platform linux src` | Both pass, 151 source files each. |
| `.tmp/a5/a5-mutants.py --check`, then one full run (`.tmp/a5/a5-mutants-c933bb3f/results.json`, log `.tmp/a5/a5-mutants.log`) | 120 mutants, 0 apply errors; see the mutant table. |
| `.tmp/a3/a4-probes.py`, `.tmp/a5/a5-probes.py` (logs in `.tmp/a5/`) | All 11 verdicts `FAILS_CLOSED`; the reused-descriptor probe is reported as the documented API limit. |
| `.tmp/a5/run-reviewer-probe.py` over `.tmp/review/opus-a4-probes.py` and `.tmp/review/sol61-a4-independent-probes.py` | See the probe table. The runner executes each archived probe statement by statement without editing it, because the new fd floor stops both probes at their first statement. |
| `.tmp/review/a2-platform-check.py` (`.tmp/a5/a5-platform-check.log`) | Windows branch ASTs, `sam3_process_ownership.py`, `editor_worker.py` and the Qwen Job spawn arguments match base `b677008`; AGENTS.md and CLAUDE.md are byte-identical. |

Development issues corrected before the final run: an undefined helper (ruff F821) was inlined. Existing tests that encoded the A4-N3 defect (guardian exit 0 after failures) now expect 1. `tests/conftest.py`'s guardian namespace gained the new arguments. A supervise-loop change broke tests that use string stand-ins for readiness, so control-identity filtering now applies only with custody. `sys.stderr` is unavailable under the patched module `sys`, so the guardian logs with `os.write(2, ...)`. An author probe hung on a blocking `recv`; its own processes were killed and the probe now selects first. The flake8 fix changed a test file while the mutant run was in progress; the change is a formatting-only line split.

**Mutant and probe table**

| Set | Result |
|---|---|
| Baselines (`BASELINE`, `M00_baseline`) | Passed. |
| Attempt 3 and 4 sets (75, anchors ported to the moved Attempt 5 lines) | 71 assertion kills; the 4 agreed equivalent survivors are unchanged (`SOL_accept_all_wait_errors`, `M02`, `M20`, `M21`). |
| A5-N1 custody (19: orphaned or EOF deposit released early, withdraw before ECHILD, no deposit before launch, acknowledgement ignored, any session event withdraws, non-regular lease accepted, unbounded custody, refusal leaks descriptors, root offers no endpoint, root keeps the worker end, cleanup pause ignores custody, custody read as a command, spawn drops the endpoint, spawn keeps the env variable, spawn and main ignore the custody flag, FLUX and Qwen runners without custody) | 19 assertion kills. |
| A5-N2 frames and poll (7: kind type unchecked, classification exception unlatched, pre-launch extra fields, pre-launch `reaped` unchecked, `done` extra fields, setup reason type unchecked, untimed poll lock) | 7 assertion kills. |
| A5-N3 exit status (7: supervise failure exits 0, supervision or cleanup error not recorded, unexpected pre-launch child exits 0, `_prove_no_children` reports clean, undelivered pre-launch exits 0, `_report_error` claims delivery) | 7 assertion kills. |
| A5-N4 descriptors (6: spawn or bind admits stdio, custody arguments admit the control fd, deposit fd unchecked, deposit env unvalidated, endpoint type unchecked) | 6 assertion kills. |
| A5-P3 locality (5: directory unchecked, network type trusted, unreadable table trusted, first-match lookup, prefix not per path component) | 5 assertion kills. |
| Totals | 121 entries: 115 assertion kills (all 44 new), 4 agreed equivalents, 2 passing baselines, 0 timeouts, 0 apply errors. |
| Author `a4-probes` (4) and `a5-probes` (7: list, object and `["ids"]` handshake kinds through the adapter; outer guardian kills the inner lease holder with custody; cleanup and supervision error-send timeouts then `done`; closed-stdin lease at spawn and binding) | All `FAILS_CLOSED`. Nested custody: the successor conflicts before the outer ECHILD and after it until custody release, then acquires. The send-timeout cases give guardian exit 1 and the caller refuses certification. |
| Opus A4 probe | Step 1 (fd 0 inheritance) refused with the new floor error; its dependent step 2 fails with `NameError`, because step 1 never produced its result. Steps 3-4 report `REACQUIRED` after a verified stop, interleaved stale replies acknowledged without a latch, and the own-reply position returns `[8]`, all unchanged. |
| Sol 6.1 A4 probe | Closed-stdin inheritance refused. The send-timeout case now raises "guardian exited without successful reaping proof". All three non-string kinds latch permanently. The probe's own nested scenario still shows `successor_acquired_before_outer_echild: true` because it models no custody; the custody version of that scenario fails closed in `a5-probes`. Its adapter handshake section reports `exception_cleanup_verified: true` only because the probe does not patch `socket.AF_UNIX` on Windows, so `spawn` stops before reading any frame. Reproduced with the Linux constants patched in `a5-probes`, it fails closed. Reused foreign descriptor 3 is still accepted (documented limit). |

**Configuration audit**

No model family/variant/task/format, provider, endpoint, GPU topology, dtype, RAM/VRAM limit, queue/worker/batch capacity, geometry, steps/guidance/strength/seed, acquisition/cache/output directory or warm-pool choice changes; `config.py` and every profile are unchanged. Sources of truth remain `config.py` (`LocalEditorSettings`, `HttpQualificationSettings`, `GpuSharingSettings`) and the managed profiles. The Attempt 3 and 4 audits below still apply to every unchanged value.

| Value / behavior | Configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Kill bound now also bounds the deposit acknowledgement, the post-ECHILD withdrawal and the `poll()` lock | Existing `editor.local.worker_kill_seconds` / `editor.local_services.<id>` -> `EditorProcessConfig.kill_seconds`; HTTP `teardown_timeout_seconds` halves | Existing `config.py` lifecycle validation and the guardian's finite-positive bound check | `configs/dev.yaml`, `configs/linux-h200.yaml`, managed FLUX/Qwen service and HTTP examples | `test_poll_takes_its_lock_within_the_configured_kill_bound_mock` (0.29 s), `test_depositor_sends_its_leases_with_a_session_and_waits_for_held_mock` (0.29 s ack timeout), `test_depositor_refuses_to_launch_without_a_held_acknowledgement_mock[timeout]`, `test_unacknowledged_withdrawal_keeps_the_root_copy_and_still_releases_locally_mock`; FLUX/Qwen runner tests with 0.41 s / 0.47 s kill halves | configurable |
| Lease directory must be local on Linux | Existing `editor.local.gpu_sharing.lease_directory`, `editor.local_services.<id>.gpu_sharing`, `knowledge.embedding.gpu_sharing` | `GpuSharingSettings` unchanged; new `require_local_lease_directory` in `gpu_lease_manager_from_settings` on Linux only | Managed editor examples, `configs/linux-h200.yaml` (field unchanged); N050, `docs/gpu-execution.md` | `test_lease_directory_on_a_network_filesystem_is_refused`, `test_unverifiable_lease_directory_locality_fails_closed`, `test_settings_check_lease_directory_locality_only_on_linux`, `test_mount_lookup_uses_the_longest_containing_mount_point`; `test_linux_project_lease_directory_is_on_a_local_filesystem` (Linux CI, `not_run`) | configurable value; check is safety-bound |
| Known network/cluster filesystem type list (`_NETWORK_FILESYSTEMS`) | None; fixed refusal list | Exact type string from mountinfo | N050 | `test_lease_directory_on_a_network_filesystem_is_refused` (nfs4, cifs with an escaped mount path, fuse.sshfs; an ext4 overmount below NFS is accepted) | safety-bound |
| Lowest inheritable descriptor (`FIRST_INHERITABLE_DESCRIPTOR = 3`) | None; POSIX standard streams | `_validated_inherited_descriptors`, `bind_gpu_lease_descriptors`, `_custody_from_arguments` | N050 | `test_spawn_rejects_invalid_inherited_descriptors_before_any_os_effect_mock` (0, 1, 2), `test_editor_adapter_hands_bound_lease_descriptors_to_each_guardian_mock` ([0], [1], [2], [7, 2]), `test_guardian_main_refuses_invalid_custody_arguments_before_supervision_mock`, `test_linux_lease_opened_on_a_closed_standard_stream_is_refused` (Linux CI, `not_run`) | protocol-bound |
| Lease deposit environment name (`IMAGE_CORRECTION_LINUX_LEASE_DEPOSIT_FD`) and custody frames (`deposit`, `held`, `withdraw`, `released`) | None; private guardian protocol | Seqpacket endpoint type, exact frame bytes and key sets; env name removed before the guardian and worker run | N050 | `test_spawn_passes_the_inherited_deposit_endpoint_and_custody_flag_mock`, `test_spawn_refuses_an_invalid_deposit_endpoint_before_any_os_effect_mock`, `test_spawn_refuses_a_deposit_endpoint_that_is_not_seqpacket_mock`, `test_deposit_frames_are_strictly_validated_mock`, `test_custody_refuses_a_bad_deposit_and_closes_every_received_descriptor_mock` | protocol-bound |
| Custody bound reuses `MAX_INHERITED_DESCRIPTORS` (100); deposited descriptors must be regular files; `MSG_CTRUNC` refused | None; resource and safety bound | `_LeaseCustody._accept` | N050 | `test_custody_refuses_a_bad_deposit_and_closes_every_received_descriptor_mock` (bound, pipe, truncated, count, json, zero, adopt, held-send cases) | safety-bound |
| `lease_custody` spawn keyword (HTTP runners `True`, editor compute guardians default `False`) | None; code-level wiring of which guardian is the cleanup-chain root | Boolean keyword; adds `--lease-custody` | N050, `docs/editors.md` | `test_injected_http_runner_failure_reaps_child_without_live_report[linux_startup_exit]` and `test_http_runner_records_a_server_that_exits_before_readiness[linux]` assert `lease_custody is True` and no `inherit_fds`; `test_custody_root_offers_its_deposit_endpoint_only_to_the_worker_tree_mock`, `test_pass_through_guardian_hands_its_upward_endpoint_on_unclosed_mock` | protocol-bound |
| Pre-launch reason `lease_custody_failed` | None; bounded reason allow-list | `SETUP_REASONS`, `PRELAUNCH_REASONS` | N050 | `test_depositor_refuses_to_launch_without_a_held_acknowledgement_mock`, `test_custody_failure_refuses_before_any_worker_exists_mock`, `test_guardian_main_refuses_invalid_custody_arguments_before_supervision_mock` | protocol-bound |
| Guardian exit status 1 after any supervision, cleanup, unexpected pre-launch child or undelivered refusal | None; failure record required by the caller's exit-0 rule | `_supervise`, `main` | N050, `docs/editors.md` | `test_undelivered_supervision_failure_still_exits_non_zero_after_reaping_mock`, `test_guardian_main_exits_non_zero_when_a_prelaunch_refusal_is_undelivered_mock`, `test_cleanup_failure_keeps_custody_until_retained_ownership_reaches_echild_mock`, `test_report_error_says_whether_the_refusal_was_delivered_mock`, updated EOF and cleanup tests expecting 1 | safety-bound |
| Exact frame typing (string `kind`, exact pre-launch refusal and `done` key sets, classifier exceptions latch, non-string setup reasons) | None; private guardian protocol | `_classify`, `_receive`, `_accept_done`, `LinuxSetupError` | N050 | `test_unverified_frame_latches_owner_and_later_done_never_certifies_mock` (new latching frames), `test_non_string_kind_is_diagnosed_and_latched_before_a_queued_done_mock`, `test_prelaunch_refusal_with_a_wrong_or_extra_field_never_certifies_mock`, `test_exact_prelaunch_refusal_followed_by_done_is_a_verified_empty_tree_mock`, `test_any_classification_exception_latches_the_owner_permanently_mock`, `test_setup_error_accepts_any_reason_type_without_raising_mock`, `test_failed_launch_error_stream_never_restores_adapter_health_mock` | protocol-bound |
| Hash-scoped sources (`linux_process_ownership.py`, `editor_process.py`, `gpu_lease.py`, `flux2_private_http.py`, `qwen21_qualification.py` bytes changed) | Existing affected scopes | Exact import-closure equality | Existing evidence contracts | 47 `test_evidence_hash_scopes.py` checks pass; every changed source was already in the stale editor, HTTP, served and Qwen scopes | artifact-bound |
| Synthetic frames, PIDs, clocks, socket and lease doubles, mount tables, real Linux fixtures | Tests only | No kernel or live execution claimed from mocks | Project-local synthetic fixtures | Skipped real Linux cases reported `not_run` | test-only |

**not_run:** full suite (prohibited here); Linux real-process execution, including the four new custody and closed-stdin tests and the local mount-table test, and Ubuntu CI; GPU, model, provider, cloud, network and install work; Linux and Windows live qualifications; visual quality; performance; physical multi-GPU; the complete durable-registry dependency census. The 13 `.venv`-dependent editor-process cases and the native Windows launcher test are blocked, not passed.

**Git delivery:** branch `codex/d5-linux-containment-20261001`, HEAD unchanged at `b677008c940ce79e317f805a6d6a028e09b1c552`. No commit, push, stash or merge. `.tmp/review/candidate-manifest.json` is refrozen with SHA-256 for the same 27 candidate files. No server, worker, guardian or GPU allocation was left running. The only processes killed were two of this attempt's own hung probe interpreters.

**Current status:** BLOCKED for OS acceptance. The Attempt 5 source candidate is ready for fresh independent review (GPT-6.1 Sol cross-family plus a fresh Opus 5.5 for this high-risk lifecycle work), not release.

**What was already done:** A4-N1 to A4-N4, Opus P3-1 to P3-3 and the Sol appendix poll lock have source, test and documentation corrections. Focused and consumer tests, static gates, the extended mutant harness (44 new mutants, all killed), author probes and both archived A4 reviewer probes, and the platform check are recorded. The configuration audit and the 27-file freeze are complete.

**What the next agent must do:** verify the freeze in `.tmp/review/candidate-manifest.json`; run the PM-managed fresh Sol 6.1 and Opus 5.5 reviews; resolve the approved native launcher arrangement; run Ubuntu CPU CI including the nested, real-tree, `--parent-pid`, lease inheritance, closed-stdin, custody-seam, nested custody kill, custody restart and mount-table cases; inventory remaining downstream registry bindings and obtain separately authorized fresh qualifications before adoption.

**What must not be repeated:** do not rerun the full suite here, release a lease (or a custody deposit) before the holder's own ECHILD, compare a frame field before checking its type, let a later `done` recertify a latched owner, report guardian exit 0 after a supervision or cleanup failure, duplicate a lease that landed on fd 0-2, trust a network lease directory, restore polling or process-group fallbacks, weaken Windows Jobs or validators, rebind historical evidence, call mocks Linux proof, link a `.venv` into the worktree, inspect credentials, install or duplicate environments, use GPUs/providers or publish from this worktree.


## Attempt 5 handoff (superseded)

**Current status:** BLOCKED for OS acceptance. The Attempt 5 source candidate is ready for fresh independent review (GPT-6.1 Sol cross-family plus a fresh Opus 5.5 for this high-risk lifecycle work), not release.

**What was already done:** A4-N1 to A4-N4, Opus P3-1 to P3-3 and the Sol appendix poll lock have source, test and documentation corrections. Focused and consumer tests, static gates, the extended mutant harness (44 new mutants, all killed), author probes and both archived A4 reviewer probes, and the platform check are recorded. The configuration audit and the 27-file freeze are complete.

**What the next agent must do:** verify the freeze in `.tmp/review/candidate-manifest.json`; run the PM-managed fresh Sol 6.1 and Opus 5.5 reviews; resolve the approved native launcher arrangement; run Ubuntu CPU CI including the nested, real-tree, `--parent-pid`, lease inheritance, closed-stdin, custody-seam, nested custody kill, custody restart and mount-table cases; inventory remaining downstream registry bindings and obtain separately authorized fresh qualifications before adoption.

**What must not be repeated:** do not rerun the full suite here, release a lease (or a custody deposit) before the holder's own ECHILD, compare a frame field before checking its type, let a later `done` recertify a latched owner, report guardian exit 0 after a supervision or cleanup failure, duplicate a lease that landed on fd 0-2, trust a network lease directory, restore polling or process-group fallbacks, weaken Windows Jobs or validators, rebind historical evidence, call mocks Linux proof, link a `.venv` into the worktree, inspect credentials, install or duplicate environments, use GPUs/providers or publish from this worktree.


## Historical Attempt 4 completion report (superseded)

**Attempt 4 (Claude Sonnet 5.5, `sonnet-implementer-high`, tier 2 attempt 4, the final tier-2 attempt, effort high) corrections are complete; acceptance remains BLOCKED.** Source candidate is ready for fresh independent re-review by Sol and Opus. The known native Windows launcher test and 13 `test_editor_process.py` cases fail only because the worktree has no `.venv` (`ProjectPathError`). Linux real-process execution and Ubuntu CI remain `not_run`.

**What changed, per finding**

- **Sol N1 (P1, restart releases GPU exclusion before retained cleanup completes):** the guardian now inherits the service's host GPU lease lock descriptors. `LinuxOwnedProcess.spawn(..., inherit_fds=...)` validates them (non-negative unique integers, at most `MAX_INHERITED_DESCRIPTORS`, each open) and passes them with `pass_fds` to the guardian only; the guardian starts the worker with `close_fds=True`. An `flock` lock belongs to the open file description, so it persists while the guardian lives and drops when the guardian exits after the ECHILD proof. `GpuLease.inheritable_descriptors()` marks the lease shared and `release()` then closes without an explicit unlock (a `LOCK_UN` would unlock for every holder); it refuses a released lease and returns nothing on Windows, where the Job kills the tree with the service. `editor_service._acquire_slot_lease` binds the descriptors to the slot's backend through the duck-typed `bind_gpu_lease_descriptors` (`EditorProcessAdapter`), unbinds before release, and releases the lease and the slot if binding fails. A restart that races a retained guardian now gets the existing `GpuLeaseConflictError` (`dedicated`) or the bounded `GpuLeaseTimeoutError` (`host_lease`), never a hang or silent admission. Limit: only services with a `gpu_sharing` profile have the exclusion; operator recovery and the other limits are in N050.
- **Sol N2 (P2, protocol failures still certified):** the owner keeps a list of reply kinds it is owed. An `ids` or `stopping` frame must match the oldest owed kind; a mismatch (for example `ids` during `stop`, then `done`), an unsolicited frame, an `ids` frame with extra keys or a list that is not unique positive integers within the process bound (`[-1]`, `[0]`, duplicates, booleans, oversize), and a `stopping` or `ready` frame with extra keys latch permanently. A request is answered only by a reply at or after its own position, so a valid stale reply is still drained. Sol's socket probes became tracked tests that keep the peer open so EOF cannot mask a mutant.
- **Sol N3 (P2, Windows `WAIT_FAILED` swallowed):** `_owner_alive` handles `ProcessOwnershipError` only for `LinuxOwnedProcess`; every other owner polls exactly as on base. A test uses the production `WindowsOwnedProcess` with a mocked `WAIT_FAILED` and asserts the snapshot raises.
- **Stale Attempt 2 harness anchors:** the two reruns that failed (M11 apply error, M14 collection error) are superseded by `.tmp/a3/a4-mutants.py`, which re-anchors M11 to the reflowed oversize check and M14 to the wrapped bound validation. The archived reviewer artifacts and `a2-mutants.py` are unchanged and no longer used; `a2-probes.py` is superseded by `a3-probes.py` and `a4-probes.py`.

Availability tradeoff, unchanged: a latched owner stays unverified for its remaining life and the owning service must be restarted. The restart now cannot take the GPU while the guardian is still finishing.

**Commands and results**

Every Python command was run from the worktree through `. .tmp/a3/a3-env.ps1` (`$py` is the canonical read-only interpreter, Python 3.12.10; worktree `PYTHONPATH`, user-site and bytecode disabled, TMP/TEMP/TMPDIR under `.tmp/a3-tmp`, mypy cache under `.tmp/mypy-a3`). Import origin was asserted as worktree `src`. Labels: unit/mock_contract are CPU tests on Windows; the lock test uses native `msvcrt` locks with a duplicated descriptor as the guardian stand-in.

| Command / evidence | Actual result |
|---|---|
| `& $py -m pytest -p no:cacheprovider --basetemp=.tmp/a4-pt1 -q tests/unit/test_linux_process_ownership.py tests/unit/test_gpu_lease.py tests/unit/test_flux2_private_http.py tests/unit/test_qwen21_qualification.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_editor_process.py tests/unit/test_local_editor.py` | **391 passed, 9 skipped, 14 failed**, 63.5 s; log `.tmp/a3/a4-focused.log`. All 14 failures raise `ProjectPathError: Required project path does not exist.` for the absent worktree `.venv` (13 in `test_editor_process.py` plus the native Windows launcher test); none is a behavior assertion. Not a pass. |
| `tests/unit/test_linux_process_ownership.py` and `tests/unit/test_gpu_lease.py` | **235 passed, 7 skipped** (Linux real-process cases, including the new real lease inheritance test, skipped: `not_run`). |
| `tests/unit/test_evidence_hash_scopes.py` | **47 passed**. |
| `test_images_edit_served_evidence`, `test_images_edit_endpoint`, `test_editor_concurrency_smoke`, `test_editor_resource_admission`, `test_editor_worker`, `test_sam3_service`, `test_managed_service_server` | **147 passed** (consumers of the changed `editor_service.py` and `gpu_lease.py`). |
| `& $py -m ruff check src tests`; `& $py -m ruff format --check src tests` | Exit 0; 361 files formatted. |
| `& $py -m flake8 src tests` | Exit 0. |
| `& $py -m mypy --platform win32 src`; `--platform linux` | Both pass, 151 source files each. |
| `& $py .tmp/a3/a4-mutants.py` (once; `.tmp/a3/a4-mutants-825f1a44/results.json`), then four N2 mutants again after the last three-line simplification (`.tmp/a3/a4-mutants-fb8e00f0/results.json`) | See the mutant table. |
| `& $py .tmp/a3/a4-probes.py` | All four probes print `FAILS_CLOSED`: unsolicited `ids` during `stop` then `done`, `ids:[-1]` then `done`, restart lease boundary with a native lock, Windows snapshot with `WAIT_FAILED`. |
| `& $py .tmp/a3/a3-sol-probes.py`, `.tmp/a3/a3-probes.py` | Sol probes still `FAILS_CLOSED`; the archived Opus failed-launch probe still fails its old fail-open assertion, as it should. |
| `& $py .tmp/review/sol61-a3-independent-probes.py` | Aborts at its first case with the new latch (`ids frame where stopping was expected`), i.e. the reproduced defect no longer reproduces; `a4-probes.py` is its tracked, finishing port. |
| `& $py .tmp/review/a2-platform-check.py` | Windows branch ASTs, `sam3_process_ownership.py`, `editor_worker.py` and the Qwen Job spawn arguments match base `b677008`; AGENTS.md and CLAUDE.md are byte-identical. |
| `git diff --check` on candidate paths | No whitespace errors (only CRLF conversion warnings). |

Development issues corrected before the final run: a stale-reply test returned the earlier `ids` because `_request` accepted any same-kind reply (fixed with reply positions); a draft service-binding test recursed through its own patch (fixed by capturing the original method); `process_ids` kept an unreachable validity re-check and kind check that a mutant proved dead (reduced to the type narrowing). No failed gate is relabelled as passed.

**Mutant and probe table**

| Set | Result |
|---|---|
| Baseline (M00) | Passed. |
| Attempt 3 set (Sol 10, Opus, extra, F5 coverage, 16 guards; M11, M14 and the stale-reply guard re-anchored) | 50 assertion kills; 4 agreed equivalent survivors (`SOL_accept_all_wait_errors` and `M02` share the independent ECHILD errno check; `M20` is a redundant qualification flag after a successful `stop`; `M21` is an unreachable non-owner telemetry fallback). |
| N1 (12: guardian drops inherited fds, skips the open check, skips descriptor validation, editor start drops the inheritance, bind ignores descriptors, release unlocks when shared, lease not marked shared, released lease shareable, Windows shares descriptors, service never binds, never unbinds, bind failure keeps the lease) | 12 assertion kills. |
| N2 (8 after removing a dead guard: wrong reply kind accepted, unsolicited reply accepted, ids values unvalidated, ids extra keys, stopping extra keys, ready extra keys, own-reply position ignored, request never registers its reply) | 8 assertion kills. |
| N3 (1: alive-on-latch for every owner) | 1 assertion kill. |
| Totals | 71 assertion kills, 4 agreed equivalent survivors, 0 timeouts, 0 apply errors, baseline passed. A ninth N2 mutant (identity re-check in `process_ids`) survived because the code was unreachable; the dead code was removed rather than excused. |

**Configuration audit**

No model family/variant/task/format, provider, endpoint, GPU topology, dtype, RAM/VRAM limit, queue/worker/batch capacity, geometry, steps/guidance/strength/seed, acquisition/cache/output directory or warm-pool choice changes. Sources of truth remain `config.py` (`LocalEditorSettings`, `HttpQualificationSettings`, `GpuSharingSettings`) and the managed profiles. The Attempt 3 audit below still applies to every unchanged value.

| Value / behavior | Configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Host GPU lease exclusion across a guardian-outlived restart | Existing `editor.local.gpu_sharing` / `editor.local_services.<id>.gpu_sharing` (`mode`, `lease_directory`, `lease_timeout_seconds`) | `GpuSharingSettings`; unchanged | Managed editor examples, `configs/linux-h200.yaml` | `test_inherited_descriptors_keep_the_native_lock_after_the_service_releases_it` (dedicated, non-default lease directory), `test_editor_service_binds_the_lease_to_its_adapter_only_while_held`, `test_editor_service_releases_the_lease_when_binding_fails`, `test_linux_guardian_keeps_the_gpu_lease_after_the_service_side_releases_it` (Linux CI, `not_run` locally); the `host_lease` timeout path is the existing bounded `GpuLeaseTimeoutError` | configurable |
| Release by close only once a lease is shared | None; mandatory behavior | `_shared_with_child` set only by `inheritable_descriptors()` | N050 | `test_unshared_release_still_drops_the_lock_even_with_a_stray_duplicate`, `test_released_lease_cannot_share_descriptors` | safety-bound |
| Windows shares no descriptors | None; Job kills the tree with the service | `sys.platform == "win32"` returns `()` | N050 | `test_windows_leases_share_nothing_and_release_normally` | safety-bound |
| Inherited descriptor list: unique non-negative integers, at most 100, each open; guardian only | None; mandatory validation | `_validated_inherited_descriptors`, `os.fstat`; failure is `LinuxLaunchError` with no owner | N050 | `test_spawn_rejects_invalid_inherited_descriptors_before_any_os_effect_mock`, `test_spawn_passes_only_the_control_endpoint_and_requested_descriptors_mock` | safety-bound (`MAX_INHERITED_DESCRIPTORS` 100) |
| Adapter binding of lease descriptors | None; wiring | Non-negative integers stored under the adapter lock; cleared with `()` | N050 | `test_editor_adapter_hands_bound_lease_descriptors_to_each_guardian_mock` | safety-bound |
| Typed reply accounting and strict `ids`/`stopping`/`ready` schemas | None; private guardian protocol | Reply kind per request; unique positive integer ids within `MAX_OWNED_PROCESSES`; no extra keys | N050 | `test_reply_of_the_wrong_kind_then_done_latches_with_the_peer_open_mock` (stop, kill, ids), `test_rejected_identity_frames_latch_permanently_even_before_done_mock` (nine frames), `test_stopping_reply_with_extra_keys_latches_mock`, `test_ready_frame_with_extra_keys_latches_mock`, `test_invalid_stale_identity_frame_latches_while_draining_mock`, `test_replies_are_matched_in_request_order_without_latching_mock` | protocol-bound |
| Alive-on-latch limited to the Linux owner | None; required behavior | `isinstance(process, LinuxOwnedProcess)` | N050 | `test_windows_owner_poll_failure_propagates_through_the_editor_snapshot_mock` (production `WindowsOwnedProcess`, mocked `WAIT_FAILED`), `test_alive_on_latch_handling_is_limited_to_the_linux_owner_mock` | safety-bound |
| Stop/wait/poll deadlines, startup bound, proof latch, reason allow-list, pre-launch ECHILD, retained-owner pacing, launch recovery | Existing `worker_*` and HTTP lifecycle fields | Unchanged from Attempt 3 | Same profiles | Attempt 3 tests, all still passing | configurable / safety-bound / protocol-bound as in the Attempt 3 audit |
| Hash-scoped sources (`linux_process_ownership.py`, `editor_process.py`, `gpu_lease.py`, `editor_service.py` bytes changed) | Existing affected scopes | Exact import-closure equality | Existing evidence contracts | 47 `test_evidence_hash_scopes.py` checks pass; `gpu_lease.py` and `editor_service.py` were already in stale editor, HTTP, served and Qwen scopes | artifact-bound |
| Synthetic frames/PIDs/clocks, duplicated descriptors, POSIX doubles, real Linux fixtures | Tests only | No kernel or live execution claimed from mocks | Project-local synthetic fixtures | Skipped real Linux cases reported `not_run` | test-only |

**not_run:** full suite (prohibited here), Linux real-process execution including the new real lease inheritance test and Ubuntu CI, GPU/model/provider/cloud/network/install work, Linux/Windows live qualifications, visual quality, performance, physical multi-GPU, and the complete durable-registry dependency census. The 13 `.venv`-dependent editor-process cases and the native Windows launcher test are blocked, not passed.

**Git delivery:** branch `codex/d5-linux-containment-20261001`, HEAD unchanged at `b677008c940ce79e317f805a6d6a028e09b1c552`. No commit, push, stash or merge. `.tmp/review/candidate-manifest.json` is refrozen with SHA-256 for 27 candidate files (three added: `gpu_lease.py`, `editor_service.py`, `test_gpu_lease.py`). No server, worker, guardian or GPU allocation was started; all test subprocesses finished.

**Current status:** BLOCKED for OS acceptance; the Attempt 4 source candidate is ready for fresh independent Sol and Opus re-review, not release.

**What was already done:** Sol N1-N3 have source, test and documentation corrections; focused tests, static gates, the re-anchored Attempt 3 mutant set plus 21 new mutants, the Attempt 4 probes and the platform check are recorded; configuration audit and freeze are complete.

**What the next agent must do:** verify the freeze; obtain the PM-managed Sol and Opus re-reviews; resolve the approved native launcher arrangement and run Ubuntu CPU CI including the nested, real-tree, `--parent-pid` and real lease inheritance cases; inventory remaining downstream registry bindings and obtain separately authorized fresh qualifications before adoption.

**What must not be repeated:** do not rerun the full suite here, release the lease before the guardian has exited, let a later `done` recertify a latched owner, accept a reply kind that was not owed, restore polling or process-group fallbacks, weaken Windows Jobs or validators, rebind historical evidence, call mocks Linux proof, link a `.venv` into the worktree, inspect credentials, install or duplicate environments, use GPUs/providers or publish from this worktree.


## Attempt 4 handoff (superseded)

**Current status:** BLOCKED for OS acceptance; the Attempt 4 source candidate is ready for fresh independent Sol and Opus re-review, not release.

**What was already done:** Sol N1-N3 have source, test and documentation corrections; focused tests, static gates, the re-anchored Attempt 3 mutant set plus 21 new mutants, the Attempt 4 probes and the platform check are recorded; configuration audit and freeze are complete.

**What the next agent must do:** verify the freeze; obtain the PM-managed Sol and Opus re-reviews; resolve the approved native launcher arrangement and run Ubuntu CPU CI including the nested, real-tree, `--parent-pid` and real lease inheritance cases; inventory remaining downstream registry bindings and obtain separately authorized fresh qualifications before adoption.

**What must not be repeated:** do not rerun the full suite here, release the lease before the guardian has exited, let a later `done` recertify a latched owner, accept a reply kind that was not owed, restore polling or process-group fallbacks, weaken Windows Jobs or validators, rebind historical evidence, call mocks Linux proof, link a `.venv` into the worktree, inspect credentials, install or duplicate environments, use GPUs/providers or publish from this worktree.


## Historical Attempt 3 completion report (superseded)

**Attempt 3 (Claude Sonnet 5.5, `sonnet-implementer-high`, tier 2 attempt 3, effort high) corrections are complete; acceptance remains BLOCKED.** Source candidate is ready for fresh independent re-review. The known native Windows launcher test, and 13 `test_editor_process.py` cases that resolve the project `.venv`, fail only because the worktree has no `.venv`. Linux real-process execution and Ubuntu CI remain `not_run`.

**What changed, per finding**

- **Opus P1-A (pre-launch wedge):** `editor_process.py::_start` records `spawn_entered` only after the guardian argv is built. A failure before spawn (expired batch deadline, missing project interpreter, log-open failure) now recovers like the Windows path through `_stop("startup_failed")`, so the adapter stays healthy and can launch again. A `LinuxLaunchError` with no owner, or whose owner is verified, recovers the same way. Only an unverified guardian (retained owner) or an unexpected exception that escaped `spawn` (a guardian may exist but is not held, tracked as `_launch_unverified`) keeps the adapter unhealthy. Probe `.tmp/review/opus-rr-probe_prelaunch_wedge.py`: first start `ServiceDeadlineError`, adapter healthy and verified, no process or open log; the second start reaches spawn (the probe's own double then raises `AssertionError`, which by design is the fail-closed unexpected-exception case).
- **Sol F1 (failure stream later recertified):** `LinuxOwnedProcess` has a monotonic latch (`_unverified_reason`). Any frame the protocol state cannot explain latches the owner permanently: error frames outside the single pre-launch refusal, malformed or non-object frames, unknown kinds, a duplicate or post-refusal `ready`, unsolicited `ids`/`stopping`, a `done` that is not reaped or lacks an integer code, EOF without proof, an oversize frame and a nonzero guardian exit. `poll`, `wait`, `stop`, `process_ids`, `terminate`, `kill`, `_finish` and `close` refuse a latched owner. A later `done`, even one queued behind the failure, never certifies it. `snapshot()` reports a latched owner alive instead of raising.
- **Sol F2 (cleanup errors vanishing):** the guardian `_cleanup` remembers the first signal, procfs or wait error and raises "reported an error before reaping completed" when ECHILD is finally reached. The guardian then sends `error/cleanup_unverified`, keeps ownership until ECHILD and only then sends `done`; the caller latches on the error frame, so the later `done` cannot certify. `check_linux_ownership_setup` attaches the owner to a stop failure.
- **Sol F3 (stop deadline rebuilt at the final wait):** `stop` computes one absolute deadline and passes it to `_request` and the new `_wait_until(deadline)`; lock, send, every receive, guardian exit and terminal proof share it. Public `wait` uses the same internal function.
- **Sol F4 (pre-launch EOF `done` without ECHILD):** the guardian's EOF-before-launch branch and `main()`'s setup-failure branch call `_prove_no_children`/`_retain_ownership`, so `done` is sent only after `waitpid(-1, WNOHANG)` raises ECHILD; a live unexpected child produces `cleanup_unverified` and retained ownership.
- **Sol F5 (coverage):** retention-loop sleep pacing (`test_retained_ownership_paces_each_unsuccessful_iteration_mock`), the precise SEQPACKET launch diagnostic (`test_missing_seqpacket_support_is_a_precise_launch_error_without_a_guardian_mock`), the `worker_spawn_failed` reason end to end through real guardian `main` and the caller handshake (`test_guardian_worker_spawn_failure_keeps_its_precise_reason_mock`, new fixture branch in `tests/conftest.py`) and a real Linux `--parent-pid` fixture (`test_linux_worker_parent_pid_argument_is_its_immediate_guardian`, skip-guarded, `not_run` locally).
- **Sol F6 (P3, stale inventory):** STATUS now lists `flux-http-native-mask` and `flux-http-c06` HTTP reports in the concrete stale inventory (19 report paths). Their downstream approvals belong to the PM census, which remains `not_run`.
- **Opus P3-A:** a valid late `ready` after a handshake timeout and stale `ids`/`stopping` replies to a timed-out request are drained through request/reply accounting (`_outstanding`) instead of being taken as an acknowledgement or latching (`test_late_ready_and_stale_replies_are_valid_precursors_of_done_mock`, `test_stale_reply_to_an_earlier_request_is_skipped_not_taken_as_acknowledgement_mock`, `test_late_ready_after_a_handshake_timeout_drains_to_a_verified_failure_mock`).
- **Opus P3-B:** `KeyboardInterrupt` and `SystemExit` are re-raised unchanged, and only after verified cleanup; an interrupt during cleanup hands the owner over inside `LinuxLaunchError`. An oversize teardown frame is reported as a teardown error, a handshake oversize keeps the `handshake_oversize` reason (`test_oversize_frame_wording_depends_on_handshake_state_mock`).

Availability tradeoff, recorded in N050: a latched owner stays unverified for its remaining life and the owning service must be restarted; the guardian then sees caller EOF and finishes cleanup. This deliberately favors never reporting a failure as success over automatic recovery.

**Commands and results**

Every Python command was run from the worktree through `. .tmp/a3/a3-env.ps1` (`$py` is the canonical read-only interpreter, Python 3.12.10; worktree `PYTHONPATH`, user-site and bytecode disabled, TMP/TEMP/TMPDIR under `.tmp/a3-tmp`, mypy cache under `.tmp/mypy-a3`). Import origin was asserted as worktree `src`.

| Command / evidence | Actual result |
|---|---|
| `& $py -m pytest -p no:cacheprovider --basetemp=.tmp/a3-pt2 -q tests/unit/test_linux_process_ownership.py tests/unit/test_flux2_private_http.py tests/unit/test_qwen21_qualification.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_editor_process.py tests/unit/test_local_editor.py` | **335 passed, 8 skipped, 14 failed**, 60.9 s; log `.tmp/a3/a3-focused.log`. All 14 failures raise `ProjectPathError: Required project path does not exist.` for the absent worktree `.venv` (13 in `test_editor_process.py` plus the native Windows launcher test); none is a behavior assertion. A later run through a `.venv` junction to the canonical environment was rejected by project containment ("Path must remain inside the project root"), so the junction was removed with `rmdir` (canonical environment intact) and the limit stands. |
| `tests/unit/test_linux_process_ownership.py` alone | **179 passed, 6 skipped** (Linux real-process cases skipped). |
| `tests/unit/test_evidence_hash_scopes.py` alone | **47 passed**. |
| `& $py -m ruff check src tests`; `& $py -m ruff format --check src tests` | Both exit 0; 361 files formatted. |
| `& $py -m flake8 src tests` | Exit 0. |
| `& $py -m mypy --platform win32 src`; `--platform linux` | Both pass, 151 source files each. |
| `& $py .tmp/a3/a3-mutants.py` (once; results `.tmp/a3/mutants-0f560462/results.json`), then the two survivors only (`.tmp/a3/mutants-c4e1809a/results.json`) after strengthening tests | See the mutant table. |
| `& $py .tmp/a3/a3-sol-probes.py` | All six Sol probes print `FAILS_CLOSED` (both error-then-done recertification cases, post-launch cleanup-error launch, signal error, pre-launch EOF proof, stop deadline). |
| `& $py .tmp/a3/a3-probes.py` (port of `a2-probes.py`) | Both failed-launch states false/false; the archived Opus probe's old fail-open assertion now fails as expected; procfs-failure retention recovers only via mock ECHILD; stop double consumes 0.4595 of 0.46 seconds with a verified owner. |
| `& $py .tmp/review/opus-rr-probe_prelaunch_wedge.py` | See the Opus P1-A row above. |
| `& $py .tmp/review/a2-platform-check.py` | Windows branch ASTs in `editor_process.py` and `flux2_private_http.py`, the `qwen21_qualification.py` Job spawn arguments, `sam3_process_ownership.py` and `editor_worker.py` bytes match base `b677008`; AGENTS.md and CLAUDE.md are byte-identical. `images_edit_qualification.py` is not in the candidate. |

Development failures corrected before the final run: existing tests rewritten for the new contracts (bound validation now raises `LinuxLaunchError`, EOF-before-launch needs an ECHILD proof, stop uses the real `_wait_until`); ruff B023, RUF043 and RUF059; one wrong expected number (0.06, not 0.05) in a public-`wait` deadline test; an `AttributeError` in a test `finally` that masked an earlier failure. No failed gate is relabelled as passed.

**Mutant and probe table**

| Set | Result |
|---|---|
| Baseline (M00) | Passed. |
| Sol Attempt 2 set (10) | 9 assertion kills; `SOL_accept_all_wait_errors` is an agreed equivalent survivor (the independent errno check still rejects everything but ECHILD). |
| Opus set (M01, M01b, M03-M12, M14-M19, M08b, M22, M23) | 21 assertion kills; M11 and M14 anchors ported to the new oversize and wrapped-bounds code. M02, M20, M21 are the agreed equivalent survivors (same errno guard; redundant qualification flag after a successful `stop`; unreachable non-owner telemetry fallback). |
| Extra Attempt 2 broad-errno mutant | Assertion kill. |
| Sol F5 coverage set (no retention sleep, generic SEQPACKET text, generic `worker_spawn_failed` reason) | 3 assertion kills. |
| Attempt 3 guard mutants (16: latch no-op, any error reason before done, stop rebuilds deadline, stale reply never counted, forgotten cleanup error, pre-launch EOF skips ECHILD, retention without SIGKILL, unknown frame accepted, `_finish` ignores latch, launch error drops owner, interrupt wrapped, oversize teardown not latched, editor recovers an unverified launch, editor recovers an unexpected spawn error, editor stop ignores `_launch_unverified`, owner reported dead when latched) | 14 killed in the first run. `A3_unknown_frame_accepted` and `A3_finish_ignores_latch` survived: the unknown-kind case only failed because a later EOF latched the owner, and the `_finish` guard had no direct test. Tracked tests were strengthened (parametrized `test_done_queued_behind_an_unexplained_frame_never_certifies_mock`, new `test_latch_wins_even_when_a_terminal_proof_was_already_accepted_mock`); both mutants were then killed. |
| Totals | 50 assertion kills, 4 agreed equivalent survivors, 0 timeouts, 0 apply errors, baseline passed. |

**Configuration audit**

No model family/variant/task/format, provider, endpoint, GPU topology, dtype, RAM/VRAM limit, queue/worker/batch capacity, geometry, steps/guidance/strength/seed, acquisition/cache/output directory or warm-pool choice changes. Sources of truth remain `config.py` (`LocalEditorSettings`, `HttpQualificationSettings`) and the managed profiles. Rows cover every changed operational behavior and retained-literal category; the Attempt 2 audit below still applies to every unchanged value.

| Value / behavior | Configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Stop/wait/poll deadline: one absolute bound through lock, send, receive, guardian exit and terminal proof | Existing `worker_shutdown_seconds` + `worker_kill_seconds`, reduced by a supplied stop timeout | Positive finite bound (3600 ceiling); `_remaining` refuses an expired deadline | dev, linux-h200, FLUX/Qwen examples; N050 | `test_stop_uses_single_absolute_lock_send_receive_wait_deadline_mock` (0.1 override), `test_stop_refuses_to_wait_past_its_deadline_after_a_scheduling_pause_mock`, `test_public_wait_uses_one_deadline_for_lock_guardian_exit_and_proof_mock`, `test_stop_refuses_lock_timeout_without_sending_mock` | configurable |
| Worker startup / guardian handshake bound (unchanged value, now a `LinuxLaunchError` on invalid bound) | `worker_startup_timeout_seconds` -> `startup_timeout_seconds` | Existing finite positive schema; helper bound validation | Same profiles | `test_spawn_validates_bounds_before_any_os_side_effect_mock` (invalid values and 3601), `test_editor_handshake_uses_remaining_batch_startup_budget_mock` (0.41) | configurable |
| Permanent unverified latch | None; mandatory behavior | Monotonic; a later `done` cannot clear it | N050 | `test_unverified_frame_latches_owner_and_later_done_never_certifies_mock` (all frames x all methods), `test_done_queued_behind_an_unexplained_frame_never_certifies_mock`, `test_latch_wins_even_when_a_terminal_proof_was_already_accepted_mock`, `test_unverified_owner_reports_alive_to_editor_snapshot_mock` | safety-bound |
| Pre-launch reason allow-list (`prctl_unavailable`, `subreaper_not_set`, `procfs_unavailable`, `worker_spawn_failed`) accepted once before `done` | Private guardian protocol | One refusal, only before `ready`; everything else latches | N050 | `test_a_second_never_launched_refusal_or_one_after_ready_latches_mock`, `test_real_setup_reason_survives_main_and_spawn_handshake_mock`, `test_guardian_worker_spawn_failure_keeps_its_precise_reason_mock` | protocol-bound |
| Request/reply accounting and late `ready` drain | Private guardian protocol | Reply accepted only for an outstanding request | N050 | The three Opus P3-A tests above | protocol-bound |
| Pre-launch EOF and setup-failure proof require ECHILD | Guardian behavior | `_prove_no_children`; unexpected child -> `cleanup_unverified` and retention | N050 | `test_supervisor_checks_eof_before_launch_and_requires_echild_mock`, `test_supervisor_eof_with_a_live_child_or_wait_error_is_unverified_mock` | safety-bound |
| First cleanup error reported even after ECHILD | Guardian behavior | Error frame before `done`; caller latches | N050 | `test_transient_cleanup_error_before_echild_is_reported_unverified_mock`, `test_guardian_reports_a_transient_cleanup_error_before_its_done_proof_mock`, `test_error_then_done_from_a_real_cleanup_error_never_certifies_the_owner_mock` | safety-bound |
| Retained-owner pacing | `REAPER_POLL_SECONDS` 0.01 (responsiveness quantum, no deployment meaning) | Positive | N050 | `test_retained_ownership_paces_each_unsuccessful_iteration_mock` | safety-bound |
| `LinuxLaunchError(owner)` for every spawn failure; interrupts re-raised unchanged after verified cleanup | Required behavior | `owner is None` means no guardian exists | N050 | `test_interrupt_is_reraised_unchanged_after_verified_launch_cleanup_mock`, `test_interrupt_never_drops_an_owner_whose_cleanup_is_unverified_mock`, `test_interrupt_during_cleanup_hands_the_owner_over_mock`, `test_a_started_guardian_is_wrapped_even_if_wrapping_is_interrupted_mock`, `test_spawn_half_closes_and_keeps_failed_owner_mock` | safety-bound |
| Editor recovery versus retention (`spawn_entered`, `_launch_unverified`, `_owner_alive`) | Required behavior; Windows path unchanged | Pre-spawn failures recover; unverified or unexpected post-spawn failures stay unhealthy | N050 | `test_expired_deadline_before_spawn_recovers_like_windows_mock`, `test_missing_project_interpreter_before_spawn_recovers_mock`, `test_log_open_failure_before_spawn_recovers_mock`, `test_launch_error_without_an_unverified_guardian_recovers_mock`, `test_unexpected_exception_escaping_spawn_keeps_launch_unverified_mock`, `test_failed_launch_error_stream_never_restores_adapter_health_mock`, `test_prelaunch_failure_reaches_the_service_caller_and_keeps_service_healthy_mock` | safety-bound |
| Diagnostics: SEQPACKET message and bounded oversize wording | Protocol messages | No arbitrary host text on the wire | N050 | `test_missing_seqpacket_support_is_a_precise_launch_error_without_a_guardian_mock`, `test_oversize_frame_wording_depends_on_handshake_state_mock` | protocol-bound |
| Hash-scoped sources (`editor_process.py`, `linux_process_ownership.py` bytes changed) | Existing affected scopes | Exact import-closure equality | Existing evidence contracts | 47 `test_evidence_hash_scopes.py` checks pass; stale list in STATUS gains two HTTP reports | artifact-bound |
| Synthetic frames/PIDs/clocks, POSIX doubles, real Linux fixtures | Tests only | No kernel or live execution claimed from mocks | Project-local synthetic fixtures | Skipped real Linux cases reported `not_run` | test-only |

**not_run:** full suite (prohibited here), Linux real-process execution including the new `--parent-pid` fixture and Ubuntu CI, GPU/model/provider/cloud/network/install work, Linux/Windows live qualifications, visual quality, performance, physical multi-GPU, and the complete durable-registry dependency census. The 13 `.venv`-dependent editor-process cases and the native Windows launcher test are blocked, not passed.

**Git delivery:** branch `codex/d5-linux-containment-20261001`, HEAD unchanged at `b677008c940ce79e317f805a6d6a028e09b1c552`. No commit, push, stash or merge. `.tmp/review/candidate-manifest.json` is refrozen with SHA-256 for every candidate file. No server, worker, guardian or GPU allocation was started; all test subprocesses finished.

**Current status:** BLOCKED for OS acceptance; the Attempt 3 source candidate is ready for fresh independent re-review, not release.

**What was already done:** every Attempt 2 review finding (Opus P1-A, P3-A, P3-B; Sol F1-F6) has source, test and documentation corrections; focused tests, static gates, both reviewer mutant sets with ports, both probes sets and the wedge probe are recorded; configuration audit and freeze are complete.

**What the next agent must do:** verify the freeze; obtain fresh PM-managed Sol/Opus re-reviews; resolve the approved native launcher arrangement and run Ubuntu CPU CI including the nested, real-tree and `--parent-pid` cases; inventory remaining downstream registry bindings and obtain separately authorized fresh qualifications before adoption.

**What must not be repeated:** do not rerun the full suite here, discard unresolved ownership, let a later `done` recertify a latched owner, restore polling or process-group fallbacks, weaken Windows Jobs or validators, rebind historical evidence, call mocks Linux proof, link a `.venv` into the worktree, inspect credentials, install or duplicate environments, use GPUs/providers or publish from this worktree.


## Attempt 3 handoff (superseded)

**Current status:** BLOCKED for OS acceptance; the Attempt 3 source candidate is ready for fresh independent re-review, not release.

**What was already done:** every Attempt 2 review finding (Opus P1-A, P3-A, P3-B; Sol F1-F6) has source, test and documentation corrections; focused tests, static gates, both reviewer mutant sets with ports, both probe sets and the wedge probe are recorded; configuration audit and freeze are complete.

**What the next agent must do:** verify the freeze; obtain fresh PM-managed Sol/Opus re-reviews; resolve the approved native launcher arrangement and run Ubuntu CPU CI including the nested, real-tree and `--parent-pid` cases; inventory remaining downstream registry bindings and obtain separately authorized fresh qualifications before adoption.

**What must not be repeated:** do not rerun the full suite here, discard unresolved ownership, let a later `done` recertify a latched owner, restore polling or process-group fallbacks, weaken Windows Jobs or validators, rebind historical evidence, call mocks Linux proof, link a `.venv` into the worktree, inspect credentials, install or duplicate environments, use GPUs/providers or publish from this worktree.


## Historical Attempt 2 completion report (superseded)

**Attempt 2 corrections are complete; acceptance remains BLOCKED.** The known native Windows launcher test requires the absent worktree `.venv`. Linux real-process execution remains `not_run`; Ubuntu CPU CI and fresh independent re-review are still required.

**What changed, per finding**

- **P1 failed launch:** `linux_process_ownership.py` half-closes writes with SHUT_WR and requires done/reaped plus guardian exit zero. `LinuxLaunchError` retains unresolved ownership. `editor_process.py` keeps the adapter unhealthy/unverified and refuses reuse or empty-stop recertification. Both reviewer failure probes now show `cleanup_verified=False, healthy=False`.
- **P1/P2 unresolved cleanup:** the guardian retains the subreaper after procfs/enumeration/signal errors or a missed absolute shutdown+kill window. It reports unverified, then continues direct-child SIGKILL/adoption/reaping until ECHILD. Known direct children are removed when reaped; worker exit status survives a timeout. N050 documents indefinite outstanding ownership and the D-state non-direct-descendant limit. No polling or process-group fallback was added.
- **P2 diagnostics:** bounded prerequisite reason codes survive the guardian main/handshake. FLUX and Qwen preflight tests assert the real caller message naming PR_SET/GET_CHILD_SUBREAPER support/permission, with kernel/process boundaries mocked; additional tests cover flag/procfs reason codes.
- **P2 total deadline:** lock acquisition, send, each receive and final wait share one absolute stop deadline. The reviewer double now consumes 0.4554 seconds against 0.46 seconds; the tracked lock/send/receive/wait test uses a 0.1-second override.
- **P2 proof/guard coverage:** error, EOF and stale ids frames from an exited guardian are rejected by poll/wait/stop; close refuses. Negative errno/live-child, exact signal targets, parent-PID argv, worker status, fd inheritance, parser and deadline tests are tracked. A nested real Linux guardian test is included but not run here.
- **P2 configuration gap:** actual FLUX/Qwen Linux runner spawn arguments are captured under startup 7.3/6.7 seconds and total teardown 0.82/0.94 seconds, split 0.41/0.47 per phase. These tests kill M22/M23.
- **P3:** oversize checks have specific assertions; missing procfs children fails; spawn validates bounds before OS effects; worker control-fd inheritance is forbidden; guardian stdin/stdout detach after launch; handshake counts inside Linux batch/startup and HTTP readiness budgets; guardian PIDs are excluded from telemetry. The 3600 ceiling is classified below. STATUS lists 17 concrete stale report paths and three known authorization blobs without reading/hashing those blobs. D5 appended headings are corrected to `##`; docs identify other Linux process-group paths outside D5. Windows Job launch/termination branches match the base AST; `sam3_process_ownership.py` and `editor_worker.py` match the base source exactly.

The implementation uses the existing lifecycle configuration, with no new model/provider/device/resource/inference/path/default selection. Error retention is a safety invariant, not an implicit warm pool. Updated files are the ownership helper, editor adapter, two HTTP runners, shared/test fixtures and regression tests, and Attempt 1's docs/task/context/index. Existing affected source inventories already include the helper; the exact hash-closure tests still pass. Historical evidence and PM's pre-existing D3 edit remain untouched.

**Commands and results**

Every Python command selects the canonical read-only interpreter through `. .tmp/review/a2-env.ps1`, with worktree PYTHONPATH, disabled user-site/bytecode, TMP/TEMP/TMPDIR under `.tmp/a2-tmp`, and mypy cache under `.tmp/mypy-a2`. Import origin was asserted by `& $py .tmp/review/a2-origin.py`: worktree `src`, canonical `.venv`, Python 3.12.10.

| Command / evidence | Actual result |
|---|---|
| `& $py -m pytest -p no:cacheprovider tests/unit/test_linux_process_ownership.py tests/unit/test_flux2_private_http.py tests/unit/test_qwen21_qualification.py tests/unit/test_evidence_hash_scopes.py --basetemp=.tmp/a2-final-focused-2 -q` | **203 passed, 7 skipped, 1 failed**, 60.31 s; log `.tmp/review/a2-final-focused-2.log`. Failure: `test_windows_venv_launcher_and_real_child_share_the_owned_job`, absent worktree `.venv`. All 47 hash-scope checks pass. Skips: five Linux ownership cases, one Linux procfs case, one absent ignored diagnostic fixture. Unit/mock_contract evidence only. |
| `& $py -m ruff check --no-cache src tests` | Passed, exit 0. |
| `& $py -m ruff format src tests`; `& $py -m ruff format --check --no-cache src tests` | Final format check passed, 361 files formatted, exit 0. |
| `& $py -m flake8 src tests` | Passed, exit 0. |
| `& $py -m mypy --platform win32 src`; `& $py -m mypy --platform linux src` | Both passed, 151 source files each. |
| `& $py .tmp/review/a2-mutants.py` | Final current-runtime/current-test copied-source runs: baseline passed; 31 assertion kills, four equivalent survivors, zero timeouts/apply errors. Logs/results under the path named by `.tmp/review/a2-mutants-final.log`. |
| `& $py .tmp/review/a2-probes.py` | Both failed-launch states false/false; procfs failure reports unverified and retains ownership until mock recovery/ECHILD; stop double 0.4554 <= 0.46. Original Opus probe prints false/false and its old fail-open assertion fails as expected (1 failed); wrapper expects that historical assertion to fail. |
| `& $py .tmp/review/a2-platform-check.py` | Base Windows AST comparisons, unchanged ownership/worker source and AGENTS/CLAUDE byte equality passed. |
| `git diff --check -- README.md docs/ implementation-notes.md tasks/ src/ tests/` | Passed. Git warns about line-ending normalization; no whitespace defect. |

The reviewer harness definitions were loaded from their unchanged archived scripts. The Attempt 2 port updates moved mutation anchors and uses current tracked test files, with per-child copied-source import-origin assertions and unique project-local temporary directories. It adds the runner-callsite selector to the wiring cases. It does not alter tracked tests for mutation. Permanent-failure probe doubles are ported to finite recovery after unverified reporting, so the owner-retention behavior can be observed without an infinite mock run. Initial development failures (missing mock POSIX constants, frozen configuration assignment, fixture signature and formatting) were corrected before the final checks; no failed gate is relabelled passed.

**Mutant table**

| Reviewer set / mutants | Result |
|---|---|
| Sol: skip GET, subreaper setup, final cleanup, live-child guard, actual signal delivery, deadline failure, reaped flag, owner EOF, parent-PID rewrite | **9 assertion kills**. EOF now fails an assertion instead of hanging. |
| Sol: accept all wait errors | **Equivalent survivor**: the new independent errno check still rejects everything except ECHILD. |
| Opus: M01, M01b, M03–M12, M14–M19, M08b, M22, M23 | **21 assertion kills** (M13_DISABLED is excluded, as in the review). |
| Opus M02 | **Equivalent survivor**, same independent ECHILD errno guard as Sol. |
| Opus M20 | **Equivalent survivor**: successful real `stop` already requires terminal proof/exit zero before the redundant qualification flag expression. A failed stop prevents report publication. |
| Opus M21 | **Equivalent survivor**: the altered non-owner Linux fallback is unreachable under the supported factory, which always returns LinuxOwnedProcess; Windows telemetry returns Job identities earlier. |
| Extra Attempt 2 broad-errno mutation removing the independent errno guard | **Assertion kill** by `test_non_echild_errno_never_proves_completeness_mock`. |

**Configuration audit**

No model family/variant/task/format, provider, endpoint, GPU topology, dtype, RAM/VRAM limit, queue/worker/batch capacity, geometry, steps/guidance/strength/seed, acquisition/cache/output directory or warm-pool choice changes. Sources of truth remain `config.py` (`LocalEditorSettings`, `HttpQualificationSettings`) and their managed profiles. Rows below cover every changed operational behavior and retained-literal category.

| Value / behavior | Configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Mandatory guardian; retained failed-launch/error ownership | Required Linux adapter; no selector | SET/GET, ECHILD, status, done/reaped and exit zero; no fallback | All managed Linux editor profiles; N050 | `test_failed_launch_never_recertifies_or_allows_reuse_mock`, `test_spawn_half_closes_and_keeps_failed_owner_mock`, `test_guardian_keeps_ownership_after_unverified_cleanup_mock`, `test_failed_handshake_requires_done_reaped_and_zero_guardian_exit_mock` | safety-bound |
| Worker startup / batch handshake | `editor.local.worker_startup_timeout_seconds` / `editor.local_services.<id>.worker_startup_timeout_seconds` -> `EditorProcessConfig.startup_timeout_seconds` | Existing finite positive schema; remaining batch/startup bound | dev, linux-h200, FLUX/Qwen examples | `test_linux_editor_callsite_uses_configured_bounds_and_reaping_proof_mock` (8.2); `test_editor_handshake_uses_remaining_batch_startup_budget_mock` (0.41) | configurable |
| Worker TERM grace | `worker_shutdown_seconds` -> `shutdown_seconds` | Existing finite positive validation | Same managed profiles | Callsite 0.31; `test_cleanup_uses_nondefault_grace_kill_and_adoption_with_mock_kernel` (0.017) | configurable |
| Worker KILL/reap budget | `worker_kill_seconds` -> `kill_seconds` | Existing finite positive validation; expired initial window is unverified | Same managed profiles | Callsite 0.73; cleanup 0.029; `test_cleanup_deadline_failure_cannot_certify_reaping` | configurable |
| HTTP startup, including handshake | `editor.services.<route>.http_qualification.startup_timeout_seconds` | Strict finite float, >0, <=300 | dev, private FLUX, native-mask FLUX, Qwen example | `test_injected_http_runner_failure_reaps_child_without_live_report[linux_startup_exit]` (7.3); `test_http_runner_records_a_server_that_exits_before_readiness[linux]` (6.7); preflight 3.7 | configurable |
| HTTP total teardown and acknowledgement | `editor.services.<route>.http_qualification.teardown_timeout_seconds` | Strict finite float, >0, <=120; one absolute caller bound | Same HTTP profiles | Actual spawn tests 0.82/0.94 -> 0.41/0.47 per phase; `test_linux_teardown_requires_subreaper_proof_with_mock_process`; preflight 0.82 | configurable |
| Stop override and blocking operations | Existing shutdown+kill, reduced by supplied stop timeout | Positive finite bound; lock/send/receive/wait remaining time | N050; route teardown forwarded | `test_stop_uses_single_absolute_lock_send_receive_wait_deadline_mock` (0.1), `test_stop_refuses_lock_timeout_without_sending_mock`; reviewer double 0.46 | configurable |
| Equal phase split, single reaper, retained-owner loop and 0.01 quantum | Derived existing lifecycle budgets / required safety behavior | Absolute window; after expiry report unverified and keep ownership | N050; no new abandonment/warm-pool default | Cleanup/deadline/retention tests; `test_worker_status_survives_expired_cleanup_without_resignalling_reaped_pid_mock`; real Linux cases not_run | safety-bound |
| 3600-second helper ceiling | `validate_linux_ownership_bounds` | Positive finite maximum, above schema maxima; never used as a default | N050 | `test_linux_ownership_rejects_invalid_deadlines`, `test_spawn_validates_bounds_before_any_os_side_effect_mock` (3601 and invalid types/numbers) | safety-bound |
| prctl 36/37, enable 1/ABI zeros, procfs path, POSIX signals/wait flags, parent-PID argv | Linux kernel / worker protocol | Only errno ECHILD proves completeness; sole-reaper direct-child authority | N050 | Non-ECHILD/live-child/signal-target/parent-argv/missing-procfs tests; setup GET tests | protocol-bound |
| Control kinds/keys/reason codes, framing, exit 0/1, fd 0/1, SHUT_WR/MSG_PEEK, 131072/+1 parser limits | Private guardian protocol | Bounded frames/codes; strict reaped/status; half-close and fd exclusion | N050 | `test_real_setup_reason_survives_main_and_spawn_handshake_mock`, exited-guardian proof tests, specific oversize test, parent/fd test, pipe-detach test, EOF-before-launch test | protocol-bound |
| MAX_OWNED_PROCESSES 4096 and bounded reap batch | Existing shared safety cap | Fail on census excess; batch exhaustion is not ECHILD | N050 | `test_guardian_thread_process_and_reap_bounds_fail_closed_mock` | safety-bound |
| Worker-only telemetry; exclude guardian PIDs | Existing configured RSS budgets; no budget change | Snapshot is observational, never proof/signal authority | N050; existing managed resource profiles | `test_tree_telemetry_excludes_outer_and_nested_guardians_mock`; real nested case not_run | safety-bound |
| Selected source, no shared bytecode and minimal `python -c pass` preflight | Existing selected checkout/env; no artifact-path change | Explicit source and read-only shared environment; full CPU handshake/cleanup | Existing profiles; N050 | Import-origin assertion; preflight budget/real-diagnostic mocks; Linux child-origin assertions not_run | safety-bound |
| Qualification hash inventories | Existing affected base/service/HTTP/served scopes | Exact import-closure equality | Existing evidence contracts | 47 `test_evidence_hash_scopes.py` checks pass; concrete stale files in STATUS | artifact-bound |
| Synthetic PIDs/frames/deadlines, POSIX doubles and finite hang guards | Tests only | No model/provider/kernel execution claimed from mocks | Tiny project-local synthetic fixtures | Requested focused selection; five Linux ownership cases skipped/not_run | test-only |

**not_run:** full suite (expressly prohibited in this worktree), Linux real-process execution/Ubuntu CI, GPU/model/provider/cloud/network/install work, Linux/Windows live qualifications, visual quality, performance, physical multi-GPU and a complete durable-registry dependency census. Native Windows launcher acceptance is blocked, not passed. Known stale reports/authorizations retain their bytes; no replay or rebinding was performed.

**Git delivery:** branch `codex/d5-linux-containment-20261001`, unchanged HEAD `b677008c940ce79e317f805a6d6a028e09b1c552`. No commit, push, stash or merge. `.tmp/review/candidate-manifest.json` is refrozen with SHA-256 for all 24 candidate files, including the untouched pre-existing PM D3 change. Ignored scripts/logs/results and the manifest itself are outside the Git candidate inventory. All test/harness subprocesses finished; no development server or model worker was started.

**Current status:** BLOCKED for OS acceptance; Attempt 2 source candidate is ready for fresh independent re-review, not release.

**What was already done:** all consolidated findings have source/test/documentation corrections; focused mock/unit/hash checks, static gates, both reviewer mutation sets and probes are recorded; configuration audit, concrete known stale inventory and 24-file freeze are complete.

**What the next agent must do:** verify the freeze; obtain fresh PM-managed Sol/Opus re-reviews; resolve the approved native launcher arrangement and run Ubuntu CPU CI including nested/real trees; inventory remaining downstream registry bindings and obtain separately authorized fresh qualifications before adoption.

**What must not be repeated:** do not rerun the full suite here, discard unresolved ownership, restore polling/process-group fallbacks, weaken Windows Jobs or validators, rebind historical evidence, call mocks Linux proof, inspect credentials, install/duplicate environments, use GPUs/providers or publish from this worktree.


## Attempt 2 handoff (superseded)

**Current status:** BLOCKED for OS acceptance; Attempt 2 source candidate is ready for fresh independent re-review, not release.

**What was already done:** all consolidated findings have source/test/documentation corrections; focused mock/unit/hash checks, static gates, both reviewer mutation sets and probes are recorded; configuration audit, concrete known stale inventory and 24-file freeze are complete.

**What the next agent must do:** verify the freeze; obtain fresh PM-managed Sol/Opus re-reviews; resolve the approved native launcher arrangement and run Ubuntu CPU CI including nested/real trees; inventory remaining downstream registry bindings and obtain separately authorized fresh qualifications before adoption.

**What must not be repeated:** do not rerun the full suite here, discard unresolved ownership, restore polling/process-group fallbacks, weaken Windows Jobs or validators, rebind historical evidence, call mocks Linux proof, inspect credentials, install/duplicate environments, use GPUs/providers or publish from this worktree.


## Historical Attempt 1 completion report (superseded)


- **Work completed:** added `linux_process_ownership.py` and Windows-runnable
  mock contracts plus four skip-guarded Linux real-process cases. Routed managed
  compute, FLUX HTTP and Qwen HTTP through a dedicated guardian on Linux. Added
  the module to affected base/service/HTTP/served hash inventories. Updated
  README, editor/GPU guides, N050/index, implementation plan/notes and task state.
- **Design choice and evidence:** isolated PR_SET/GET_CHILD_SUBREAPER verification
  precedes work. A private non-inherited seqpacket socket detects caller death;
  single-threaded direct-child signalling cannot race PID reuse; repeated
  adoption/reaping must reach kernel ECHILD before terminal proof. The guardian
  is independent of the dying caller. This avoids a cgroup deployment/storage
  exception and the incomplete proof of ancestry polling. See N050 for the API
  signature inspection and limitations. Windows Job runtime behavior is preserved.
- **Result and evidence:** all commands use the user-supplied shared read-only
  interpreter and `.tmp/review/env.ps1`, which sets the exact requested isolation,
  source, offline and worktree temporary/cache environment. The initial import
  assertion verified `image_correction` under this worktree `src`, Python 3.12.10,
  isolated prefix and canonical pip. No dependency installation occurred.
  - `python -m pytest -p no:cacheprovider tests/unit/test_linux_process_ownership.py -q`:
    **28 passed, 4 skipped**, 0.63 s (mock_contract; four real Linux cases not_run).
    Final command also used `--basetemp=.tmp/pytest-d5-supplement` to keep its
    temporary tree separate from the full-suite run. Five supplementary parser,
    thread/process-census and reap-batch guard cases were added while that full
    suite was running; the runtime candidate was unchanged. They passed here and
    are not included in the full suite's earlier collection/counts.
  - `python -m pytest -p no:cacheprovider tests/unit/test_linux_process_ownership.py tests/unit/test_qwen21_qualification.py tests/unit/test_flux2_private_http.py tests/unit/test_sam3_process_ownership.py tests/unit/test_evidence_hash_scopes.py -q -k 'not test_windows_venv_launcher_and_real_child_share_the_owned_job'`:
    **167 passed, 6 skipped, 1 deselected**, 60.01 s. This was before the four
    additional supervisor EOF/ordering and five census/parser guard mock cases,
    which subsequently passed in the 28-test dedicated suite. Native Windows launcher test was explicitly
    excluded here after it failed for the absent worktree `.venv`; not called passed.
  - `python -m ruff check src tests`: **passed**.
  - `python -m ruff format --check src tests`: **361 files already formatted**.
  - `python -m mypy --platform win32` and `python -m mypy --platform linux`:
    **passed**, each checking **151 source files**. Logs are under `.tmp/review/`.
  - Exactly one full CPU suite, `python -m pytest -p no:cacheprovider -q`:
    **5264 passed, 64 failed, 47 skipped, 14 errors, 3 warnings**, exit 1,
    **587.12 s**. This is a failed gate, not success. `.tmp/review/full-suite.log`
    preserves the complete output. Runtime source was unchanged during/after it.
    Failure inventory: CLI 1, review operator 1, editor process 13, FLUX native
    launcher 1, Qwen acquisition 4, Qwen capacity-one CLI 1, Qwen mutations 7,
    SAM process 20, SAM worker 10, native atomic Job launch 6. All 14 setup errors
    are in Qwen prompt preflight. Source/trace inspection associates 57 failures
    with absent worktree `.venv` or strict worker/CLI prefix equality; the seven
    copied-source mutation children and 14 processor fixtures fail on absent
    `models/editors/qwen-image-2.1/official/processor`. No baseline run was made,
    so this is environment/source diagnosis rather than an independent baseline
    pass. Warnings: one upstream Starlette deprecation and two test-thread
    exceptions caused by missing `.venv`. No test was relabelled passed/skipped.
  - `git diff --check`: passed; AGENTS.md/CLAUDE.md remain byte-identical.
- **Problems, risks and remaining work:** the worktree lacks `.venv`, while
  existing native process tests require a contained `<worktree>/.venv` executable
  and reject the canonical interpreter's outside path. Shared dependency reads
  alone cannot satisfy that runtime validator. The test-launcher clarification
  is pending; no shim, duplicate environment, validator bypass or dependency
  installation was attempted. The approved Qwen processor directory is also
  absent and was not copied/downloaded. Native Windows acceptance and Linux CPU CI remain
  gates. Linux GPU/model/provider, cloud, visual/quality/performance and physical
  multi-GPU evidence are **not_run**. Separate served/capacity-one qualifiers keep
  their own Windows-only launch restrictions; this task lifts the specified
  FLUX/Qwen private HTTP refusals, not all Linux live gates.
- **Git and freeze:** branch `codex/d5-linux-containment-20261001`, unchanged HEAD
  `b677008c940ce79e317f805a6d6a028e09b1c552`; no commit/push/stash/merge. Candidate
  manifest is `.tmp/review/candidate-manifest.json`, listing Git candidate
  differences against `b677008` with relative paths and SHA-256. Ignored test
  outputs/logs and the manifest itself are outside that Git candidate inventory.
  The initial worktree already
  contained PM model-assignment edits in the D3 and D5 briefs; D3 was preserved
  untouched and is labelled pre-existing in the manifest. No old evidence
  bytes, report binding or authorization was changed.
- **Lessons learned:** Windows-runnable Linux mock tests must supply missing POSIX
  constants without invoking Linux syscalls; explicit platform guards plus Linux
  mypy prevent Windows stubs from either rejecting or hiding Linux-only code.

### Attempt 1 configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Required Linux mechanism and caller-death ownership | No selector: mandatory per-tree subreaper guardian; `linux_process_ownership.py` | SET and GET must succeed; procfs children and seqpacket prerequisites; no fallback | All managed editor profiles on Linux; no new YAML value | `test_subreaper_setup_fails_closed_with_mock_kernel`, `test_subreaper_selection_verifies_flag_and_procfs_with_mock_kernel`, `test_supervisor_refuses_before_spawning_when_subreaper_setup_fails_mock`, `test_non_linux_launch_refuses_without_popen` | safety-bound |
| Worker guardian startup budget | `LocalEditorSettings.worker_startup_timeout_seconds` -> `EditorProcessConfig.startup_timeout_seconds` | Existing finite positive schema/process bounds; helper rejects bool/nonfinite/out-of-range | `dev.yaml`, `linux-h200.yaml`, `flux2-klein-native-mask.example.yaml`, `qwen-image-2-1.example.yaml`, `r1-private-flux-evaluation.example.yaml` | `test_linux_editor_callsite_uses_configured_bounds_and_reaping_proof_mock` observes 8.2 seconds; `test_linux_ownership_rejects_invalid_deadlines` | configurable |
| Worker TERM grace | `LocalEditorSettings.worker_shutdown_seconds` -> `EditorProcessConfig.shutdown_seconds` | Existing finite positive schema/process bounds | Same managed profiles | Callsite mock observes 0.31; `test_cleanup_uses_nondefault_grace_kill_and_adoption_with_mock_kernel` uses 0.017 | configurable |
| Worker KILL/reap budget | `LocalEditorSettings.worker_kill_seconds` -> `EditorProcessConfig.kill_seconds` | Existing finite positive schema/process bounds; no terminal proof on deadline failure | Same managed profiles | Callsite mock observes 0.73; cleanup override uses 0.029; `test_cleanup_deadline_failure_cannot_certify_reaping` | configurable |
| HTTP ownership preflight and guardian startup | `editor.services.<route>.http_qualification.startup_timeout_seconds`, `HttpQualificationSettings` | StrictFloat, finite, >0 and <=300; helper finite bound | `dev.yaml`, FLUX/Qwen service examples; H200 profile remains its existing SDXL topology | `test_linux_http_preflight_uses_configured_startup_and_total_teardown_mock` observes 3.7; FLUX and Qwen failure-before-GPU tests | configurable |
| HTTP total TERM/KILL teardown and stop acknowledgement | `editor.services.<route>.http_qualification.teardown_timeout_seconds`, `HttpQualificationSettings` | StrictFloat, finite, >0 and <=120; stop acknowledgement and wait share one caller deadline | `dev.yaml`, FLUX/Qwen service examples | Preflight mock splits 0.82 into 0.41/0.41; `test_linux_teardown_requires_subreaper_proof_with_mock_process` observes 2.5 stop bound; invalid deadline cases | configurable |
| Equal phase split (`/ 2`), one isolated reaper/thread, 10 ms maximum polling quantum | Internal required lifecycle proof; not a selectable warm pool or model scheduling policy | Finite phase deadlines; sole reaper prevents PID reuse; fixed responsiveness bound to caller death/child exit | N050; no new profile value | Non-default phase/deadline mock tests; supervisor EOF/stop ordering mock; real Linux tests pending CI | safety-bound |
| PR_SET/GET_CHILD_SUBREAPER 36/37, enable 1 and ABI zeros; Linux platform dispatch; POSIX signal/wait flags, kernel `/proc/<pid>/task/<tid>/children`; worker `--parent-pid` rewrite | Linux platform adapter | Verified GET flag, required kernel interface, sole direct-child reaping; no OS-policy change | N050 | Setup failure/success mocks; `test_reaping_requires_kernel_echild_and_retains_worker_status`; EOF/stop supervisor mocks | protocol-bound |
| Control JSON kinds/keys, ASCII/newline seqpacket framing, exit 0/1, 131072-byte limit and overread +1 | Private guardian wire constants | Bounded frames; strict required terminal kind/reaped flag/int exit code; absent/oversized proof refuses | N050 | `test_missing_or_invalid_reaping_proof_never_marks_cleanup`, `test_control_eof_malformed_and_oversized_frames_fail_closed`; supervisor terminal proof ordering tests | protocol-bound |
| MAX_OWNED_PROCESSES=4096 process/thread census and bounded reap batch | Existing safety cap reused in guardian | Reject oversized census; reap batches yield to deadlines; ECHILD required | N050 | `test_guardian_thread_process_and_reap_bounds_fail_closed_mock`; cleanup/deadline/reaping mocks; Linux live enumeration not_run | safety-bound |
| Exact source selection and no shared dependency bytecode writes | Selected checkout `src` and existing worker environment; no new artifact location | Guardian overrides PYTHONPATH to its own source parent and PYTHONDONTWRITEBYTECODE=1; workers inherit selected env | Existing profile cache/temp paths; N050 | Parent import-origin assertion; real Linux child import-origin assertion in each process fixture (not_run here) | safety-bound |
| Minimal `python -c pass` preflight work | Internal CPU prerequisite exercise only | Full ownership handshake and cleanup; never advertises editing capability | No profile/model/provider default | Preflight override mock; real Linux guardian tests pending CI | safety-bound |
| Qualification source inventory entries | Existing base/service/HTTP/served hash scopes | Exact entry-root import closure equality and copied-manifest mutation checks | Existing evidence contracts | `tests/unit/test_evidence_hash_scopes.py` passed in focused aggregate; old reports become stale | artifact-bound |
| Synthetic tiny workers, 8/20/30 second finite hang guards, mock PIDs/statuses/deadlines and missing POSIX constants | Tests only | Linux real-process cases skip on Windows; generated markers under project_tmp | No runtime profile | 28 passed / four Linux cases not_run locally | test-only |

## Attempt 1 handoff

- **Current status:** BLOCKED for native Windows acceptance in this worktree;
  source candidate available for independent review. Linux live remains not_run.
- **What was already done:** isolated Linux guardian, compute/HTTP wiring,
  required configuration impact/audit, neutral contracts, skip-guarded Linux
  process tests, hash inventories, design/docs, Ruff and both mypy platforms.
- **What the next agent must do:** resolve the native test launcher without
  changing dependencies or widening runtime path validation, and provide the
  approved project-local processor prerequisites for affected tests; review the frozen
  manifest with fresh Sol and Opus reviewers (PM-managed high-risk review). Run
  Linux CPU CI after PM delivery. Only then execute separately authorized fresh
  Linux/GPU qualifications and inventory dependent stale authorizations. Do not
  adopt this candidate as release-ready while any acceptance gate is unresolved.
- **What must not be repeated:** do not rerun the capability audit, install or
  duplicate the shared environment, inspect credentials, weaken Job/path/proof
  checks, revive polling-only cleanup, rebind stale evidence, claim Linux live
  results or perform Git delivery from this implementation worktree.

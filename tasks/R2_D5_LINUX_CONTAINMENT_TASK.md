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

## Completion report

(Filled by the implementer.)

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**

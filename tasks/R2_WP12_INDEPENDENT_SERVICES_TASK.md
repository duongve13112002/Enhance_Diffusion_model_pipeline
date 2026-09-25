# R2 WP12: independently deployable services, editor Images Edit endpoint and re-qualification

## Task brief (master)

- **Task name:** R2-WP12-INDEPENDENT-SERVICES.
- **Plan:** the WP12 section of [R2 task](R2_CONFIGURABLE_EDITOR_BACKENDS_TASK.md), steps 1-10. That section plus this brief are authoritative.
- **User decisions (`tasks/STATUS.md`):**
  - 3 (P2-B plus P2-A, P3-8, P3-A at the WP12 start);
  - 4 (FLUX three references at 1536x1024);
  - 7-10 (`/v1/images/edits` for every local editor, correction only through it, extension allowlist, mask encoding);
  - 14 (`strength`);
  - 18 (away policy);
  - 19 (composite);
  - 23 (P3-B, P3-C, P3-1);
  - decisions 20-23 of 2026-09-25 in the R2 plan (independent deployment, HTTPS plus key with a configurable TLS location, `dedicated` or `host_lease`, Docker plus compose, editor services first);
  - the WP11 open P3-A: move the colour-signature check before the editor call as an advanceable refusal.
  - The PM decision pending user review (N035) is to try Qwen-Image-2.1 at 1536x1024 in the re-qualification.
- **Why phases:** most WP12 code lives in evidence-hashed service files. To pay for GPU re-qualification only once, every code phase lands first (A0-A2, CPU only), then a single live phase (B) re-qualifies everything.
  - Phase C (Docker and compose) is static, and may run in parallel with B.
  - Phases run in sequence because they share `config.py` and the service modules.

| Phase | Scope | Agent definition | Evidence |
|---|---|---|---|
| WP12-0 | Read-only audit of every service (step 1), saved as a note before any code change | `sonnet-researcher-medium` | code inspection |
| WP12-A0 | Store and test hardening: P3-B (lock heartbeat survives a transient OSError), P3-C (the flaky `test_api_request_deadline_cancels_slow_async_body` bound, root-caused), P3-1 (a per-commit token that detects generation reuse in the correction, ledger and knowledge stores), WP11 P3-A (colour pre-check before the editor call) | `opus-implementer-high` | unit |
| WP12-A1 | Service independence: standalone profiles (step 2), inbound key authentication (step 3), TLS `service` and `proxy` modes (step 4), GPU `dedicated` and `host_lease` (step 5), bounded admission with a documented backpressure status and deadlines (step 6, CPU part) for correction, VLM, SAM 3, each editor and knowledge/embedding | `opus-implementer-high` plus `security-review` in QA | unit, mock_contract |
| WP12-A2 | Editor endpoint: `/v1/images/edits` in `editor-serve` for SDXL, FLUX.2 Klein and Qwen-Image-2.1 (step 9: OpenAI alpha masks, versioned extension allowlist including `strength`); correction reaches local editors only through the WP7 executor as `self_hosted` routes, with `/v1/edit` kept for qualification and smoke tools; P2-B deadline clamp (remove the strict xfail and add the QA's non-rounding control request), P3-8 literal, P3-A `<|image_pad|>` input rejection, P2-A per-caller admission timestamps in service and HTTP reports | `opus-implementer-high` | unit, mock_contract |
| WP12-B | One live GPU re-qualification pass on the 8 GB machine: SAM 3; managed llama.cpp if staled; SDXL, FLUX.2 Klein and Qwen-Image-2.1 service, concurrency and HTTP evidence through the new endpoint; P2-A batch window sized from measured arrival gaps; FLUX ordered references (three at 1536x1024); a Qwen 1536x1024 attempt; then the loopback cluster smoke (step 8) with every service as its own process, HTTPS with a test-generated certificate under `.tmp/`, dummy keys, `host_lease`, concurrent correction jobs, and recorded overlap, queueing, latency and VRAM | `opus-implementer-high` with gpu-live-run | gpu_live |
| WP12-C | Dockerfiles per service with pinned bases, an example compose file and a compose validation test (step 7); the image build stays `not_run` | `sonnet-implementer-medium` | static |
| WP12-D | Deployment guide and docs (step 10); PM consolidation | PM | docs |

- Each phase gets its own independent QA (`opus-qa-high`; `sonnet-qa-medium` for WP12-C) before commit. Each passing phase is committed and pushed.

### Configuration impact (master; each phase copies its part into its handoff)

- Per service:
  - a standalone profile with only its own section plus common paths and logging;
  - `inbound_api_key_file` (required on a non-loopback bind);
  - TLS mode `none | service | proxy`, with certificate and key paths under `.secrets/` or trusted proxy addresses;
  - the GPU sharing mode (`dedicated | host_lease`), lease directory and lease acquisition timeout;
  - explicit concurrency, queue and deadline limits.
- The correction service's downstream identity bindings: endpoint, protocol version, model identity and key file.
- The editor Images Edit endpoint:
  - route `strength` in the extension allowlist, with evidence;
  - the batch window from measurement;
  - the deadline clamp, a protocol or safety invariant.
- Store tokens (P3-1): an internal integrity invariant, not a user setting unless the audit finds otherwise.
- Docker and compose carry no runtime default. Models, caches and secrets are mounted from project-local paths.

### Constraints for every phase

- `.venv` only, with caches and temp under the project root. LF only. Patch scripts go through the Write tool, never Bash heredocs. Never open `.secrets/`.
- Tests generate dummy keys and certificates under `.tmp/`.
- No paid or cloud calls. On the GPU, one heavy model at a time; bound every wait, stop every process and confirm the GPU baseline.
- Never re-bind stale evidence. Only phase B regenerates evidence, through the documented live procedures.
- Apply the away policy (item 18) for new ambiguities, labelled "PM decision pending user review".

## Phase reports

_Each phase appends its Completion report, Configuration audit and Handoff below._

### WP12-0 audit: done (2026-09-26)

- Written by a Sonnet 5 agent (`sonnet-researcher-medium`) as [N036](../docs/note/N036-wp12-service-independence-audit.md); the PM added an addendum on SDXL and SAM 3 hash scope.
- **Findings that shape A1:**
  - SAM 3 and the editor already have an inbound `hmac.compare_digest` check, but `managed_service_server.py` never passes `authorization_value`. This is a wiring gap.
  - Embedding has no authentication primitive.
  - Correction and knowledge have authorizer extension points, but only a loopback development implementation exists.
  - The VLM is locked to `127.0.0.1`.
  - There is no TLS support, no `/health` route on knowledge or embedding, and no cross-process GPU coordination.
- **Hash scope:** SDXL service evidence hashes `editor_service.py` and its siblings. SAM 3 has no code-hash binding.

### WP12-A0 brief: store and test hardening (dispatch after WP10 is committed)

- **Assignment:**
  - Claude Code, Claude Opus 5.5 (`opus`), `opus-implementer-high`.
  - Hard: concurrency and integrity changes in the durable stores.
  - Effort high. Skills: config-audit, handoff-report.
- **Scope:**
  1. **P3-B:** the `model_artifacts.py` lock heartbeat must survive a transient `OSError`. It retries within the stale-age budget and makes the owner fail closed (abort the bootstrap) before another process can take over. Add a deterministic test.
  2. **P3-C:** root-cause the full-suite failure of `test_api_request_deadline_cancels_slow_async_body` (`elapsed` 0.318 s against a 0.15 s bound).
     - Fix the cause, whether it is test design (wall-clock bound under load) or a real cancellation latency.
     - Widening the bound needs a written justification that the cancellation contract is still asserted.
  3. **P3-1:** add a per-commit token so a reader can detect generation reuse (ABA) in the correction store, the reviewed-authorization and ledger store, and the knowledge store. These are the three stores fixed in `41c2430`.
     - The token is an internal integrity invariant, not a setting.
     - Add a regression test that fails on the old code.
     - Preserve compatibility with existing on-disk records, or fail closed with a precise migration error; do not rewrite user data silently.
  4. **WP11 P3-A:** run the composite colour-signature compatibility check before the editor is called, when the source's colour chunks make a mismatch certain for a route whose declared output is untagged. Surface it as an advanceable refusal (the next route may run).
     - Treating an untagged candidate as sharing the source colour space stays forbidden: it needs a user decision.
     - Keep the post-call check.
  5. **WP10 QA follow-ups** (see the WP10 section of `tasks/STATUS.md`):
     - P3-1: replace `pickle.loads` in `scripts/wp10_vlm_live_requalification.py` with a JSON edit request.
     - P3-2: catch `ValueError` from `os.path.commonpath` in `vlm_evidence._contained` and treat it as not contained.
     - P3-3: rename `record_in_result` to `warn_and_continue`, or carry the flag into the job result. Either way, profiles keep `fail`.
     - P3-4: add public seams for the driver's use of `correction_runtime._planning_request` and `runtime._managed_clients`.
     - P3-5: document the shared evidence-directory pruning behaviour.
     - These change hashed VLM files. Do not re-run live; mark the WP10 manifest as stale in the handoff, because WP12-B re-runs the managed llama.cpp re-qualification.
- **Do not edit:** the evidence-hashed service files (`editor_*`, `flux2_*`, `qwen21_*`, `managed_service_server.py`, `concurrency.py`, `local_editor.py`) or `scripts/`. If a fix needs one, stop and report.
- **Configuration impact:**
  - None expected. P3-B's retry uses the existing stale-age and heartbeat settings; if a new operational value appears, it must be configured and tested.
  - Declaring each route's output colour behaviour for P3-A may need a route field. If so, report it before adding it (away policy: fail closed).
- **Gates:** the same as WP10, plus a 200-run repetition of each new concurrency regression test (on the old code and on the new code).

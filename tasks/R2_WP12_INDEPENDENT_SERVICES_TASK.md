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

### WP12-A0 completion report (2026-09-26)

- **Assignment as run:** Claude Code, Claude Opus 5.5, `opus-implementer-high`; hard; effort high; skills config-audit and handoff-report. CPU only. Nothing was committed.
- **Scope note:** the PM's dispatch message permitted editing `scripts/wp10_vlm_live_requalification.py` for WP10 P3-1 and P3-4; no other `scripts/` file and no evidence-hashed service file was edited.

**Result by item:**

1. **P3-B, lock heartbeat (done).**
   - `InterProcessArtifactLock` retries a transient read or touch failure every interval. The refresh budget is `stale_after - interval`.
   - The lock is marked lost when the budget runs out or the file is removed or retokened. `ensure_held()` runs before promotion; the bootstrap then raises `ArtifactLockLostError`, does not promote and does not delete the shared cache.
   - Tests: a real-thread transient-error test plus manual-clock budget, takeover and removal tests, and a bootstrap-abort test.
2. **P3-C, flaky API deadline test (root-caused and fixed).**
   - Cause: `execute_planning` ran synchronous SQLite writes on the event loop; `add_artifact` held the loop for 0.25-0.28 s under 16 CPU burners.
   - Fix: every planning store step runs in a worker thread through `run_non_abandonable_thread`, and a cancellation during the PLANNING transition settles the started job.
   - The test and its 0.15 s bound are unchanged, so no widening justification is needed.
   - New tests: `test_planning_store_io_never_runs_on_the_event_loop_thread` (4 gate outcomes) and `test_cancellation_while_planning_begins_settles_the_started_job`.
3. **P3-1, per-commit tokens (done)** in the correction store (schema 6), the Gemini ledger (schema 4) and the knowledge store (schema 3).
   - The shared logic is in `src/image_correction/commit_identity.py`.
   - Migration is additive and fails closed on inconsistent token state; no record is rewritten.
   - Regression tests: `test_restored_generation_reached_again_by_another_instance_is_detected`, `..._by_another_ledger_is_detected` and `test_store_detects_a_restored_generation_reached_again_by_another_instance` (1 and 2 lost commits each). Migration, missing-token and immutability tests were also added.
4. **WP11 P3-A, colour pre-check (done; new route field, PM decision pending user review).**
   - `candidate_color_metadata: untagged | undeclared` is required on composite routes and `null` on `native_only`.
   - An untagged route with a colour-tagged source is refused before the editor call as `composite_route_output_color_mismatch`. The code is in `COMPOSITE_PRECALL_REFUSALS`, so the ordered policy advances. The post-call check is kept.
   - `dev.yaml` declares `untagged`. For SDXL and FLUX.2 this rests on code inspection plus the colour-chunk-free raw candidates in `runs/r2-wp11-live`; for Qwen-Image it rests on code inspection only (QA P3-7). The external vLLM-Omni and SGLang examples declare `undeclared`.
5. **WP10 QA follow-ups (done).**
   - P3-1: the driver rebuilds the edit request from JSON plus hash-checked `source.png` and `mask.png`; there is no pickle. The rebuild equals the stored pickle for `sdxl-tags-mug` (scratch check).
   - P3-2: `commonpath` `ValueError` is treated as not contained.
   - P3-3: `record_in_result` is renamed to `warn_and_continue`, the old name is rejected, and profiles keep `fail`.
   - P3-4: public `correction_runtime.planning_request` and `RequirementAuditRuntime.managed_clients`.
   - P3-5: whole-root pruning is documented.

**QA fix round (QA verdict APPROVE WITH FIXES; same assignment and constraints; 2026-09-26).** Each QA probe in `.tmp/qa-a0/` became a deterministic test. Every new or changed test fails on an isolated pre-fix copy of the working tree (`.tmp/wp12a0/preqa/`, loaded through `run_pytest.py` with the `expect_plugin` check) and passes on the new code.
- **P2-1, knowledge migration race (fixed).** `KnowledgeStore._initialize` re-reads `schema_version` after `BEGIN IMMEDIATE` and acts on that value. A store another opener already migrated to 3 is neither updated nor re-seeded. A new `_schema_version` helper runs both reads; the earlier read remains only as a fail-fast check before the DDL. Test: `test_concurrent_openers_migrate_a_schema_two_store_exactly_once`. Two openers pass the schema read (observed through a trace callback on the WAL pragma) while an external `BEGIN IMMEDIATE` blocks them. Pre-fix: the second opener raised "commit tokens conflict".
- **P2-2, lost-owner cache removal (fixed).** `InterProcessArtifactLock.still_held()` never raises. It checks the refresh budget and the token, and it treats an unreadable file as not held. The bootstrap removes the shared cache only when `still_held()` is true, whatever the error. Tests: `test_failed_bootstrap_removes_the_shared_cache_only_while_the_lock_is_held[still_held|taken_over]` (an `OSError` after a takeover keeps the new owner's cache) and `test_lock_still_held_reports_loss_without_raising`.
- **P2-3, cancel racing the planning settle (fixed).**
  - `execute_planning` now keeps two loop-owned registries. `_planning_tasks` is the cancellable window; it is released before every settle or persist await. `_planning_owners` lasts until planning returns and is used for draining.
  - `_settle_interrupted_planning` re-reads and retries once on `CorrectionJobConflictError`.
  - `_persist_planning_outcome` absorbs a conflict only when a re-read shows PLANNING with `cancel_requested`, and then settles CANCELLED. No artifact is written twice.
  - Test: `test_cancel_request_racing_the_planning_settle_ends_cancelled_exactly_once[failure|no_op]`. The request runs in the settle's worker thread, between its read and its transition. Pre-fix: `CancelledError` with the job left in PLANNING (failure case), or `CorrectionJobConflictError` (no_op case).
- **P2-4, thread-safe cancellation (fixed).** `request_cancel` hands the cancel to `_interrupt_planning`. On the owning loop it cancels directly; from another thread it schedules a check-and-cancel with `call_soon_threadsafe`. The check runs on the loop thread, so a task that already released its cancellable window, or moved on to other work, is never cancelled. Test: `test_thread_cancel_request_during_the_gate_is_thread_safe_on_a_debug_loop`, run on its own debug loop. Pre-fix: "Non-thread-safe operation invoked on an event loop other than the current one"; on the shared pytest loop the stranded task also hung teardown.
- **P2-4 grep verdict (every `.cancel()` in `src/`):**
  - Fixed: `correction_runtime.request_cancel`.
  - Safe, because they are `concurrent.futures.Future.cancel`, which is thread-safe: `concurrency.py:139,201`.
  - Safe, because they run in a coroutine on the owning loop: `candidate_coordinator.py:488`; `correction_jobs_api.py:223,414,421`; `embedding_server.py:118`; `gemini_requirement_provider.py:134,139`; `managed_embeddings.py:621`; `knowledge_api.py:459,463,494`; `knowledge_production.py:231,237,761,764`; `correction_runtime` `gate_task.cancel()`.
  - Safe, because they are synchronous helpers called only from a coroutine on the same loop: `gemini_correction_route.py:148` and `openai_images_correction_route.py:145` (`register`); `openai_images_editor.py:660` and `openai_embeddings.py:484` (`_detach_operation`).
  - Safe, because it is a `TimerHandle` cancel inside a loop future's done callback: `managed_embeddings.py:248`.
  - Safe, because they already use `loop.call_soon_threadsafe(task.cancel)`: the worker-thread `owned.cancel()` calls in both correction routes (`gemini_correction_route.py:390,399`, `openai_images_correction_route.py:375,404`).
  - Not a task cancel: `correction_jobs_api.py:874` is the async dispatcher method.
  - `candidate_coordinator.request_cancel` only sets a `threading.Event`, which is thread-safe.
- **P3-1 (fixed).** `CorrectionJobStore._reject_unknown_schema_before_ddl` refuses an unknown or newer schema, or schema 6 without its token table, before the autocommitting DDL. The authoritative check under `BEGIN IMMEDIATE` is unchanged. The literal `4` became `_LEGACY_SCHEMA_VERSION`. Test: `test_unknown_schema_is_refused_before_any_ddl[newer_schema|schema_six_without_token_table]`, which asserts that no table was added.
- **P3-2 (fixed).** A missing token now names its generation in all three stores. Example: "commit token is missing at generation N; a process from an older build may still be writing ...". A reused generation also names it: "... was reused (generation N)". The upgrade rule "stop every older process before upgrading" is in `docs/architecture.md`. Tests: `test_older_build_write_without_a_token_is_named_by_generation` (correction store and knowledge store) and `test_older_build_ledger_write_without_a_token_is_named_by_generation`. The existing ABA tests now match the named message.
- **P3-3 (fixed by validation).** `InterProcessArtifactLock.MIN_STALE_AFTER_SECONDS = 0.03`, three minimum heartbeat intervals, so the refresh budget is at least 0.02 s. The lock constructor and `ArtifactBootstrapper` reject a lower stale age. Test: `test_lock_rejects_a_stale_age_without_a_positive_refresh_budget[0.0|0.01|0.029]`. `qwen21_acquisition` configures at least 1.0 s, so it is unaffected.
- **P3-4 (documented).** The owner/waiter clock assumption is stated in the lock docstring and in `docs/model-storage.md`: the waiter compares the file mtime with wall-clock time, while the owner measures its budget with a monotonic clock. Both must share one host clock.
- **P3-5 (fixed).** The planning task is registered before the begin thread starts, and a duplicate `execute_planning` for a job already planning is refused. Test: `test_cancel_request_as_planning_begins_is_delivered_before_the_gate`. The request commits in the begin thread right after the PLANNING transition. Pre-fix: the gate still ran.
- **P3-6 (fixed).** `_inside_project` in `scripts/wp10_vlm_live_requalification.py` treats a `commonpath` `ValueError` as not contained. Test: `test_paths_without_a_common_root_are_refused_not_crashed` (a real other drive on Windows, plus a patched `commonpath` on every OS). The pre-fix check used a copy of the test file under `.tmp/wp12a0/preqa/tests/`.
- **P3-7 (documented).** `docs/editors.md` and the three `configs/dev.yaml` route comments separate the per-route evidence for `untagged`, as in item 4. Only comments changed, so the parsed settings did not. It also records that a PNG source carrying any colour chunk, including only `sRGB`, is now refused before the call on every dev route.

**QA-round repetitions:**

| Tests | Pre-fix copy | New code |
|---|---|---|
| 19 new or changed store, lock and runtime test cases | 190/190 failed (10 runs each) | passed, 60 runs each (see total) |
| `test_paths_without_a_common_root_are_refused_not_crashed` | 1/1 failed (`ValueError: Paths don't have the same drive`) | passed, 60 runs |
| `...shared_cache_only_while_the_lock_is_held[still_held]` (control) | passes (behaviour unchanged) | passed, 60 runs |
| Total on the new code: 21 cases × 60 runs | | 1,260/1,260 passed (480 + 780) |
| Concurrency subset under 16 CPU burners: knowledge openers, cache, settle race ×2, debug-loop cancel, begin cancel (7 cases) | not run under load | 420/420 passed (60 runs each) |

**Regression repetitions (200 per test and parameter, on HEAD `9f68930` code copied to `.tmp/` and on the new code):**

| Test | HEAD code | New code |
|---|---|---|
| P3-B `test_lock_heartbeat_survives_a_transient_read_error` | 200/200 failed | 200/200 passed |
| P3-1 ABA tests (3 stores × 2 parameters) | 1200/1200 failed (`DID NOT RAISE`) | 1200/1200 passed |
| P3-C `test_planning_store_io_never_runs_on_the_event_loop_thread` (4 parameters) | 800/800 failed | 800/800 passed |
| P3-C `test_cancellation_while_planning_begins_settles_the_started_job` | not a HEAD regression (behaviour test) | 200/200 passed |
| Original `test_api_request_deadline_cancels_slow_async_body` under 16 CPU burners | 4/400 failed (0.20-0.31 s) | 600/600 passed |

**Gates (all run in `.venv` with TEMP and TMP under `.tmp/`):**
- `ruff check` and `ruff format --check` on `src tests scripts`: pass.
- `flake8 src tests`: pass.
- Bare `mypy`: no issues in 129 source files.
- `compileall src tests scripts`: pass.
- Full pytest with `--cov=image_correction --cov-fail-under=85`: 3,398 passed, 17 skipped (host symlink and POSIX-mode limits), 1 xfailed (the known open P2-B deadline-rounding defect); coverage 86.20%.
- **After the QA fix round** (all gates re-run on the final tree):
  - `ruff check`, `ruff format --check`, `flake8 src tests` and bare `mypy` (129 source files): pass.
  - `compileall src scripts tests`: pass.
  - Full pytest with `--cov=src --cov-branch --cov-fail-under=85`: 3,415 passed, 17 skipped, 1 xfailed (the same known defect); coverage 86.22%.
  - `cmp AGENTS.md CLAUDE.md`, `git diff --check` and the LF check: clean.
  - `runs/` count 162 and `models/editors` count 4: unchanged.
  - No leftover processes.
- `cmp AGENTS.md CLAUDE.md`: identical.
- `git diff --check`: clean.
- LF only in changed and new files.
- `runs/` count 162 and `models/editors` count 4, both unchanged.
- No leftover processes: the burners and every test runner exited.

**Configuration audit:**

| Value or behaviour | Configuration path | Validation | Example or profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Lock refresh budget `stale_after - interval` and retry per interval | derived from the existing `InterProcessArtifactLock` stale age and interval, which callers pass | the existing constructor bounds; the budget is always positive | unchanged callers (`model_artifacts`, `qwen21_acquisition`) | `test_lock_retries_transient_refresh_failures_within_the_stale_budget` (stale 3.0), `test_lock_ensure_held_fails_closed_on_an_expired_budget_without_a_tick` | safety-bound (derived; no new setting) |
| Per-commit token: 16 random bytes, hex, immutable table per store | none (internal integrity invariant) | `is_commit_token`, table `CHECK` and immutability triggers | not applicable | ABA tests, `test_*commit_tokens_are_immutable`, missing-token and migration tests in all three stores | protocol-bound (`COMMIT_TOKEN_BYTES`) and safety-bound (triggers) |
| Store schema versions: correction 6, ledger 4, knowledge 3 | none (on-disk format) | older schema migrates additively; newer is refused | not applicable | schema-5, schema-3 and schema-2 migration tests; newer-schema refusal tests (7, 5, 4) | protocol-bound |
| `correction.preservation.<route>.candidate_color_metadata` | `config.py` `CorrectionPreservationSettings`, mapped by `correction_composition.preservation_strategy_from_settings` | `Literal["untagged","undeclared"] \| None`, required, no default; null for `native_only` and non-null for a composite | `dev.yaml` `untagged` ×3; external SGLang and vLLM-Omni examples `undeclared`; five native profiles `null` | `test_candidate_color_metadata_reaches_the_route_strategy` (`undeclared` override on one route), invalid values `null`/`srgb`/`True`, missing-key test, pipeline pre-call and post-call tests | configurable (PM decision pending user review) |
| Pre-call refusal code `composite_route_output_color_mismatch` | none | member of `COMPOSITE_PRECALL_REFUSALS` | not applicable | `test_untagged_route_refuses_a_color_tagged_source_before_the_editor` (`_may_advance` true) | protocol-bound (stable wire code) |
| `vision.reasoning_evidence.on_write_failure` value `warn_and_continue` (was `record_in_result`) | `config.py` via `vlm_evidence.EvidenceWriteFailurePolicy` | `Literal["fail","warn_and_continue"]`; the old name is rejected | every tracked profile keeps `fail` | profile-load override test with `warn_and_continue`, `test_retired_record_in_result_policy_name_is_rejected`, warn-and-continue behaviour test | configurable |
| Planning store I/O offload | none (runtime behaviour) | not applicable | not applicable | loop-thread and begin-cancellation tests | not a value; no literal added |
| Minimum lock stale age `MIN_STALE_AFTER_SECONDS = 0.03` (QA P3-3) | `InterProcessArtifactLock` constant; the configured stale age is still passed by callers (`ArtifactBootstrapper.stale_lock_seconds`, `qwen21` acquisition settings) | the lock and the bootstrapper reject a lower stale age with `ValueError` | unchanged callers; `qwen21` enforces at least 1.0 s | `test_lock_rejects_a_stale_age_without_a_positive_refresh_budget` (0.0, 0.01, 0.029 refused; 0.03 has a positive budget) | safety-bound (three minimum heartbeat intervals) |
| Settle conflict retry: exactly one re-read (QA P2-3) | none | a second conflict propagates, and only a cancel request is absorbed on the persist path | not applicable | `test_cancel_request_racing_the_planning_settle_ends_cancelled_exactly_once` | safety-bound (bounded retry) |
| Correction schema 4 named `_LEGACY_SCHEMA_VERSION` (QA P3-1) | none (on-disk format) | refused before DDL unless the version is 4, 5 or 6 | not applicable | `test_unknown_schema_is_refused_before_any_ddl` | protocol-bound |
| Named missing-token and reused-generation messages (QA P3-2) | none | not applicable | upgrade rule in `docs/architecture.md` | `test_older_build_*_named_by_generation` (3 stores), ABA tests | protocol-bound (diagnostic text) |
| WP10 driver input files `edit_request.json`, `source.png`, `mask.png` | driver CLI `--verifier-dir` (unchanged) | SHA-256 and byte count against the descriptors; refuses references and region guide | `runs/r2-wp11-live/sdxl-tags-mug` | `test_stored_edit_request_rejects_changed_or_unstored_images` | artifact-bound (file names of the stored evidence layout) |

**Stale evidence (do not re-bind; WP12-B re-runs):**
- **WP10 manifest.** `runs/r2-wp10-live/evidence-manifest.json` is stale. It hashes `config.py`, `qwen_client.py`, `requirement_runtime.py`, `vlm_evidence.py` and `scripts/wp10_vlm_live_requalification.py`, and all five changed. No live run was made.
- **FLUX and Qwen21 HTTP reports.** `flux2_private_http.IMPLEMENTATION_FILES` (config, correction_composition, qwen_client) and `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` (config, correction_composition) cover changed files. These reports were already stale.
- **Full-settings hashes.** They changed for all nine profiles with a correction section. Reviewed authorizations and R1 manifests were already stale and still fail closed.
- **Untouched evidence.** No editor, SAM or embedding implementation-hash list contains a changed file.

**Open items and risks:**
- **Remaining on-loop store I/O.** Synchronous store I/O still runs on the event loop in `run_candidates`, `request_cancel_and_interrupt`, the interrupt paths and `candidate_coordinator`.
- **Thread-unsafe cancel: fixed in the QA round (P2-4).**
- **Drain after the cancellable window.** `request_cancel_and_interrupt` and `interrupt_cancelled` drain through `_planning_owners`, so they still wait for a settle that is in progress. A request that arrives during the settle is absorbed by the settle's re-read, not by task cancellation.
- **Mixed-build writes.** An older process that writes after an upgrade now produces a named fail-closed error. Recovery (restore or re-create the store) remains manual by design.
- **Local profiles.** Ignored `configs/evaluation/*.local.yaml` profiles (10 files) lack `candidate_color_metadata` and now fail to load. The PM or user should add the key, or regenerate them with the WP10 `profile` subcommand from the updated base.
- **Unverifiable generations.** Generations committed before a store's migration have no token and stay unverifiable.
- **Unrelated STATUS change.** `tasks/STATUS.md` shows a WP10 status-line change that this phase did not make (a concurrent PM edit). It was left untouched.

**Handoff:**
- **Current status:** WP12-A0 and its QA fix round (P2-1..P2-4, P3-1..P3-7) are implemented, and every CPU gate passes. The work is uncommitted. The QA fixes have not had an independent re-review.
- **What was already done:**
  - The five items above, with their tests and the 200-run repetitions.
  - The QA fix round, with a deterministic test for every probe: each fails on the pre-fix copy and passes 60 times on the new code, and the concurrency subset also passes under CPU load.
  - Docs updated: `docs/editors.md`, `docs/qwen-vlm.md`, `docs/architecture.md` (the store upgrade rule), `docs/model-storage.md` (the lock clock assumption and minimum stale age), `configs/README.md` and `implementation-notes.md`.
  - All scratch material is under the ignored `.tmp/wp12a0/`: the HEAD copy, the pre-QA copy (`preqa/`), repetition logs, runners and patch scripts.
- **What the next agent must do:**
  - Re-check the QA fixes. The focus is the two-registry cancellation window in `correction_runtime.py`, `still_held()` and the knowledge re-read under `BEGIN IMMEDIATE`.
  - Then commit and push.
  - Record the PM decisions pending user review in `tasks/STATUS.md`: the route colour declaration and the dev `untagged` choice (Qwen-Image rests on code inspection only). Also record the store upgrade rule.
  - Update or regenerate the ignored local profiles.
  - WP12-B must re-run the WP10 managed llama.cpp requalification and the editor HTTP qualifications.
- **What must not be repeated:**
  - Do not re-run the root-cause probe for P3-C; the stack sample and the load runs are recorded above.
  - Do not re-bind the stale WP10 manifest.
  - Do not widen the P3-C bound.
  - Do not re-derive the pickle equivalence; the scratch check passed.
  - Do not re-run the QA probes in `.tmp/qa-a0/`. Their deterministic tests replace them.

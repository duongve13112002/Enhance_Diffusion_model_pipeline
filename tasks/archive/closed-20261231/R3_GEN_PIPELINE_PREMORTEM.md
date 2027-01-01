> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 GEN-PIPELINE pre-mortem attack catalogue

- **Author:** Claude Code, Opus 5.5 (`claude-opus-5-5`), effort medium; decision 130 pre-mortem written by Claude because Gemini is out of quota (decision 243). Gemini adds a supplement later.
- **Base:** worktree `.tmp/worktrees/r3-gen-pipeline` at INT `dac85fb`. Every `file:line` is in `src/image_correction/` there unless a path is given. Design and split are read from the main checkout (`docs/note/N078-generation-pipeline-design.md`, `tasks/GEN_PIPELINE_TASK_SPLIT.md` section 10, `tasks/REQUIREMENTS.md`); neither file is in this worktree yet.
- **Evidence class:** `code` (source read at `dac85fb`), `doc` (task and design files), `assumption` (labelled). No code was run, so there are no tests, mutants or commands to report.

## 1. Integration points

### 1.1 What exists and what GEN-PIPELINE must call

| Stage | Call (file:line) | Contract the orchestrator must honour |
| --- | --- | --- |
| Admission | `GenerationPipelineSettings.select_generator` `generation_registry.py:127`; `resolve_count` (same class); `plan_generation_calls` `:162` | `select_generator` does **not** check `generation_pipeline.enabled` (N-02, `R3_GEN_CONFIG_A1_REVIEW_CLAUDE.md:14`). The orchestrator must gate on `enabled` itself. `GenerationError("generator_unknown"/"generator_disabled")` and `ProductCountError` are final, with no reroute. |
| Config block | `GenerationPipelineSettings(GeneratorRegistrySettings)` `config.py:6206-6222` (`retrieval`, `enhancement`, `acceptance`; `require_explicit_profile`) | There is no `deadlines`, store path or idempotency TTL yet. `STANDALONE_SECTIONS["correction"]` `config.py:5797-5815` has no `generation_pipeline`, so the hosting profile must add it (GEN-CONFIG note, `R3_GEN_CONFIG_TASK.md:54`). |
| Plan | `plan_generation_prompt(service, *, request_id, original_prompt, allow_cloud)` `generation_planning.py:41`; `is_trusted_generation_ledger` `:25` | Exactly one call per job. An untrusted ledger skips retrieval and enhancement and caps the job with `ledger_untrusted`. The caller owns the cap (docstring at `:49-51`). |
| Keywords | `build_generation_keyword_set` `generation_retrieval.py:255`; `plan_caller_enhanced_keywords` `:178` (bounded by `budget_calls`) | At INT the enhanced planner id is `request_id + suffix` (`:197`). The escalation branch replaces this with `escalation_job_id` (see 1.3). |
| Retrieve | `retrieve_generation_references(keyword_set, *, settings, client_factory, job_id, now, horizon, generator_max_reference_images, cloud_route, cancelled)` `generation_retrieval.py:561` | **Synchronous.** It calls `client.retrieve` with a blocking `httpx.Client` (`auto_reference_client.py:149,213`). It raises `GenerationRetrievalDisabledError` when the mode is off (`:575`) and maps client errors to a text-only outcome (`:589-592`). It returns `GenerationRetrievalOutcome(bundle, images: Mapping[str, bytes], service_bundle_bytes)` `:162`. |
| Bundle | `GenerationReferenceBundleBody` `generation_references.py:207`; `generation_bundle_sha256` `:653`; `compile_generation_roster` `:673`; `prompt_conflicts_with_roster` `:667` | The digest is unkeyed. A consistent rewrite of a stored bundle passes (N2, `R3_GEN_RETRIEVAL_A2_REREVIEW_CLAUDE.md:15`). The body carries no rights policy or licence fields (`:185-232`). |
| Enhance | `PromptEnhancer.enhance(original, *, supplied, ledger, budget, generator_identity, generator_limit, request_id, original_format, references, generator_family, compose)` `prompt_enhancement.py:683` | Failure falls back to the plain prompt and records the cause (not capped). `compose` appends the code-owned roster and is measured against the budget. |
| Generate | Text: `AsyncImageGenerationClient.generate` `image_generation_client.py:293`. References: `ReferenceGenerationClient.generate(prompt, references, **fields)` `reference_generation.py:642`. Close: `:535` and `:834`. | Each client applies its **own** `request_timeout_seconds` (`image_generation_client.py:300`, `reference_generation.py:647`), not the job deadline. Above `max_concurrent_requests` the client raises `GenerationError("overloaded", 429)`. |
| Accept | `accept_generation_candidates(...)` `generation_acceptance.py:1171`; `resolve_selection` `:1114`; `select_candidate` `:1080`; `verdict_measurement_flags` `:1149`; `candidate_request_id` `:508`; `dino_identity_client_from_settings` `dino_identity_client.py:230` | Verification is trusted only if `ledger.enhanced_prompt_id is None` (`:1198`), so the ORIGINAL ledger must be passed. The caller owns the lifecycle of the verifier, judge and DINO client (`:1194`). A refused release propagates (`:1231-1262`). `resolve_selection` returns `None` while a manual wait is in progress; the caller supplies `waited_seconds`. |
| Durable pattern | `CorrectionJobStore` `correction_jobs.py:523`: idempotency `:627-714` (key sha256 plus `request_sha256`, mismatch gives `CorrectionJobConflictError`); terminal set `:180-188`; `recover_interrupted` `:2936`; store path `correction.store.database_path` `config.py:5065`, containment `:7710` | This is the pattern to mirror. It is not reused: the states differ. |
| Leases | `GpuLeaseManager.acquire_async` `gpu_lease.py:261`; `GpuLease.release` `:188`; `GpuLeaseStrandedError` `:481` | Host-local file leases. |
| Correction hand-off | `DurableCorrectionDispatcher.submit` `correction_jobs_api.py:293` | GEN-CORRECT (wave 5), not this task. GEN-PIPELINE leaves the `correcting` state as a stage stub that refuses (see invariant). |

### 1.2 What the design assumes that does not exist

| # | Assumed by | Fact at `dac85fb` | Consequence for GEN-PIPELINE |
| --- | --- | --- | --- |
| G-1 | N078 s3.8 | `generation_pipeline.py`, `generation_jobs.py`, `generation_jobs_api.py` and a CLI generation command do not exist (`cli.py` has no generation command). | New code. |
| G-2 | N078 s4 `deadlines.*` | There are no generation deadline, store or TTL settings. | New settings, each with an override test and a refusal test. |
| G-3 | R-238 (planned for GEN-PIPELINE) | Licence and attribution duties live only in the registry `RightsPolicy.license_id/attribution_duties` (`references.py:223-229`). The auto bundle freezes only `AutoBundleRights(policy_id, version_id, payload_sha256, expires_at, granted_actions, cloud_retention_allowed)` (`knowledge_auto_bundles.py:297-305`). `GenerationReferenceRecord` keeps none of these. | Duties cannot be derived from the frozen bundle. This needs a bundle schema extension (GEN-RETRIEVAL-owned module, hash-scope change) or a bound registry lookup by `policy_id`/`version_id`/`payload_sha256` (see Q-2 and PM-1). |
| G-4 | N078 s1 step 5 "release" gate | Retrieval returns raw `bytes` (`generation_retrieval.py:165`), not `AutomaticReferenceImage`. Correction has use leases, purge and revocation (`correction_jobs.py:63`, `AutoReferenceLease`); generation has none. | Undesigned: the retention, purge and revocation of reference bytes held by a generation job. |
| G-5 | N2 residual | A reloaded bundle is not re-verified anywhere. | Every reload (restart, select, GEN-CORRECT) re-verifies against `service_bundle_bytes`/`service_bundle_sha256`. |
| G-6 | R-240, escalation task `:340` | `generation_acceptance.py` has no escalation or verification-merge hook. The escalation branch (`ac7f222`) is not merged. | Build against the post-merge signatures, or with escalation not composed and refused (ES rows). |
| G-7 | N078 s3.5 "request may override" selection | Removed in select-accept a2 F-04. No request override exists. | The API refuses a `selection` field. |
| G-8 | N078 s7 orchestrator "releases" leases | The VLM, embedding, generator and DINO each deploy as their own service and take host-local leases themselves (CLAUDE.md s8). The orchestrator in the correction host owns only its in-process clients, plus a managed-local VLM if it is configured. **Assumption:** this has not been verified for every managed mode. | "Cancel releases every lease" can be proven only for leases the orchestrator owns. For remote stages the proof is that the HTTP call is cancelled and the client is closed. |
| G-9 | Opus N-2 (select-accept a2) | One `VerifierMeasurementRecord` per prompt versus per-candidate flags is undecided. | GEN-PIPELINE records per-candidate flags from `verdict_measurement_flags` and leaves the aggregate as a residual. |
| G-10 | C-01, C-02 | C-01: no test registers an external generator before a managed one (`config.py:7116-7118` mutant survives). C-02: `configs/README.md:366` still describes the root `generation` block. | C-01 becomes the test in CF-05. C-02 is a PM doc fix at acceptance. |

## 2. Fail-closed invariant (allowlist)

**Terminal states (closed set):** `completed`, `completed_unverified`, `needs_review`, `failed`, `cancelled`, `timed_out`. A refusal at admission creates no job: the request is answered 4xx/5xx with a code. Any other stored value, or an unknown state read from the store, is an integrity error and is never served as a result.

**Non-terminal states (closed set, ordered):** `accepted -> planning -> retrieving -> enhancing -> generating -> verifying -> [awaiting_selection] -> [correcting]`. Only forward edges, or an edge to a terminal state, are legal. Every transition is one compare-and-set on the stored state (expected old state plus a job version).

**`completed` (the only pass) is written by exactly one function, and only when all of these hold:**
1. The selected candidate's verdict tier is PASSED, produced by `accept_generation_candidates` for this `job_id`, with the job's `original_prompt` sha256, the original trusted ledger sha256 (`enhanced_prompt_id is None`) and the `references_sha256` of the references actually sent to the generator.
2. The job's cap set (job state: the union of caps recorded by every stage) is empty and equals the selected verdict's `cap_reasons`.
3. No stage recorded a failure, deadline, cancel, `n_incomplete` or retrieval/bundle integrity cause.
4. The selection came from `resolve_selection` under the profile's `acceptance` settings.
5. The candidate image sha256 is the one the generator returned and stored.

Everything else maps to the most severe allowlisted non-pass outcome. An exception that is not on an explicit mapping table becomes `failed` with `internal_error`. There is no default branch that yields `completed`. A manual choice or a correction never upgrades a verdict.

## 3. Attack catalogue

Test files (proposed): `tests/unit/test_generation_pipeline.py` (P), `tests/unit/test_generation_jobs.py` (J), `tests/unit/test_generation_jobs_api.py` (A), `tests/unit/test_generation_pipeline_config.py` (C). All use labelled doubles, CPU only. "Spy" means a recording double.

### 3.1 Concurrency, lifecycle and GPU lease (CL)

| ID | Scenario | Expected safe result | Pinning test |
| --- | --- | --- | --- |
| CL-01 | Two jobs are submitted at once on the 8 GB profile. | Both are admitted (202) before either finishes. CPU stages overlap. GPU stages run one heavy model at a time. The measured timeline is recorded, not claimed parallel. | P `test_concurrent_admission_overlaps_cpu_stages_serializes_gpu_stages` (concurrency test, separate from acceptance) |
| CL-02 | Job A is in `enhancing` (VLM) and job B reaches `planning` (VLM). | No second VLM residency. B waits for a lease or slot, bounded by its deadline. | P `test_vlm_stage_never_double_resident` |
| CL-03 | Interleaved jobs thrash the VLM, the generator and the VLM again. | The scheduler groups by stage residency (as in N078 s7). The reload count is recorded per job. | P `test_stage_grouping_records_model_loads` |
| CL-04 | Sync `retrieve_generation_references` is called on the event loop. | It runs in a worker thread (`asyncio.to_thread`) with a `cancelled` callable bound to the job's cancel flag. Other jobs' coroutines keep progressing. | P `test_retrieval_runs_off_loop_and_sees_cancel` |
| CL-05 | The generator client raises `overloaded` 429 (`max_concurrent_requests`). | A bounded retry inside the stage deadline. Then `failed` with `generator_busy`. Never another generator. | P `test_generator_overloaded_bounded_retry_no_reroute` |
| CL-06 | The enhancer raises mid-call, or the verifier raises. | The managed VLM is unloaded or closed in `finally`. Clients are closed on success, failure, timeout and cancel. | P `test_every_owned_client_closed_on_all_exits[success,error,timeout,cancel]` |
| CL-07 | The DINO client is built once at service start and reused. | Built per job (`dino_identity_client_from_settings` reads the key eagerly) and closed after the job. | P `test_dino_client_built_and_closed_per_job` |
| CL-08 | The DINO factory raises `DinoIdentityClientError("service_key_unavailable")`. | Metric `unavailable` with that cause, through a failing client double or a cause parameter. **Never `dino_client=None`**, which records `not_configured`. The verdict is unchanged. | P `test_dino_factory_failure_is_unavailable_not_not_configured` |
| CL-09 | `acceptance.dino` is null. | `dino_client=None` gives `not_configured`. The verdict is unchanged. | P `test_dino_absent_is_not_configured` |
| CL-10 | `GpuLeaseStrandedError` or a lease timeout on a stage the orchestrator owns. | The job ends `failed` with the cause. No hang. Other jobs proceed. | P `test_lease_stranded_fails_job_only` |
| CL-11 | Two service processes (multi-worker) open the same job store. | SQLite locking plus a claim token. A job is executed by exactly one worker. The second claim conflicts. | J `test_job_claimed_once_across_processes` (subprocess, `-X faulthandler`, own timeouts) |
| CL-12 | Service shutdown while jobs run. | In-flight calls are cancelled, owned clients closed, and jobs persisted as interrupted (IR-05). No detached process. | P `test_shutdown_cancels_and_persists` |
| CL-13 | n=5 with per-call 2 gives 3 calls; another job's reference request is ready at the same time. | Calls of different jobs with references never merge (shared conditioning). The 3 calls of one job run in one generator residency. | P `test_reference_calls_never_merge_across_jobs` |

### 3.2 Deadlines and cancel (DL)

| ID | Scenario | Expected safe result | Pinning test |
| --- | --- | --- | --- |
| DL-01 | Job deadline 60 s; generator client `request_timeout_seconds` 600. | Each call is bounded by `min(stage remaining, job remaining)` through an outer `asyncio.timeout_at`. The client timeout is not the job bound. | P `test_job_deadline_bounds_generator_call` |
| DL-02 | `deadline_monotonic` is not passed to `accept_generation_candidates`. | It is always passed (the select-accept residual). DINO and verifier stop at the job deadline. | P `test_acceptance_receives_job_deadline` (spy) |
| DL-03 | The deadline hits in `generating` after chunk 1 of 3. | Chunk 1 candidates are kept. If verification fits in the remaining time, they are verified and the job is capped `deadline_exceeded` plus `n_incomplete`, giving `completed_unverified`. Otherwise `timed_out` with the candidates retained and unverified. Never `completed`. | P `test_deadline_mid_generation_keeps_candidates_never_passes` |
| DL-04 | The deadline is reached at exactly the boundary instant. | Expired (`>=`), matching `resolve_selection` `:1140`. | P `test_deadline_boundary_is_expired` |
| DL-05 | The stage deadlines sum to more than the job deadline, or a value is non-finite, zero or negative. | Config refusal. | C `test_deadlines_refusals` |
| DL-06 | Manual selection: `selection_deadline_seconds` 3600 is greater than the remaining job deadline. | Config refuses, or the job deadline excludes the `awaiting_selection` wait (PM-3). The two must not contradict silently. | C `test_selection_wait_vs_job_deadline` |
| DL-07 | A restart loses the monotonic clock. | `deadline_at` is persisted as wall-clock UTC. On recovery, a job past its deadline becomes `timed_out`, and a manual wait computes `waited_seconds` from the persisted start. | J `test_recovered_deadline_from_wall_clock` |
| DL-08 | A wall-clock jump backwards during a run. | Running deadlines use the monotonic clock. Wall time is used only for persistence and bundle expiry. A backwards jump never extends a running job. | P `test_clock_jump_does_not_extend_deadline` |
| DL-09 | Cancel during `retrieving`; the client maps the cancel to an `AutoReferenceClientError` code. | The job is `cancelled`, **not** `retrieval_unavailable` followed by text-only generation. The orchestrator checks its cancel flag after every stage call before acting on the result. | P `test_cancel_during_retrieval_is_cancelled_not_unavailable` |
| DL-10 | Cancel and completion race. | One compare-and-set wins. A late cancel returns 409 with the terminal state. A late completion after cancel is discarded and artifacts are kept as non-result. | J `test_cancel_completion_race_single_winner` |
| DL-11 | Cancel in `awaiting_selection`, or a select arriving after cancel. | `cancelled`. Select gets 409. | A `test_select_after_cancel_conflict` |
| DL-12 | Cancel on an unknown job, or a job of another actor. | 404, with no existence leak (correction `_owned_job` pattern, `correction_jobs_api.py:1323`). | A `test_cancel_foreign_job_404` |

### 3.3 Failure table (FT, design section 5)

One parametrized test, P `test_failure_table[row]`, asserts per row: the terminal state, the cap set, the evidence field, which stages ran (spies) and that `completed` is unreachable when a cap is set.

| ID | Design row | Trap to pin |
| --- | --- | --- |
| FT-01 | Ledger untrusted | Retrieval and enhancer spies are **not called**. Plain text generation. Cap `ledger_untrusted`. |
| FT-02 | Negation scope unproven | The keyword is excluded and the job capped. Other keywords still retrieved. |
| FT-03 | No entity / no keywords | `retrieve_generation_references` returns `not_retrieved`. **No cap.** |
| FT-04 | No match (all) | Text-only, **not capped**. Can reach `completed`. |
| FT-05 | Partial no match | Matched keywords sent. No cap. |
| FT-06 | Retrieval unavailable (setup, transport, auth, principal, binding, expiry) | Text-only plus `retrieval_unavailable` plus the cause. Capped. Never `completed` (R-229). |
| FT-07 | Over cap | `dropped_by_cap` with scores. Generation proceeds. Not capped unless a keyword lost its top. |
| FT-08 | `query_unsupported` | Capped. |
| FT-09 | `keyword_limit_exceeded` | Top-k kept. Not capped. |
| FT-10 | Prompt (user or caller-enhanced) already has an index token | References dropped. Capped `prompt_image_index_conflict`. |
| FT-11 | Enhancement rejected or VLM failure | Plain prompt plus the cause. Not capped. The acceptance ledger is still the original. |
| FT-12 | Roster over budget | References dropped. Text-only call. Capped. **The identity judgement receives no references** (the references passed to acceptance equal the references sent). |
| FT-13 | Generator hard limit | Extra references dropped by score. Capped only if a keyword lost its top. |
| FT-14 | Soft limit strict or warning | Per policy; the record matches. |
| FT-15 | Generator error or timeout (all chunks) | `failed`. Generator spy shows exactly one generator id. No reroute. |
| FT-16 | Some chunks fail | Produced candidates are ranked. `n_incomplete` is a cap. Seeds of the failed chunk recorded. |
| FT-17 | Verifier unavailable | `completed_unverified`. |
| FT-18 | Identity unknown, mismatch or contradicts | Not passed. |
| FT-19 | Job deadline | See DL-03. |
| FT-20 | Cancel | See DL-09 to DL-11. |
| FT-21 | n above `n.max`, unknown or disabled generator, cloud without `allow_cloud` | Refused at admission. **No job row and no planner call.** |
| FT-22 | Gemini budget exhausted | `failed`, no fallback. Only if GEN-GEMINI is merged; else the kind is refused at config. |
| FT-23 | Correction failure, bundle expired before correction | GEN-CORRECT. In GEN-PIPELINE, `correction.mode != off` is refused until that task lands (no stub path). |
| FT-24 | Pipeline `enabled: false` with an enabled generator (N-02) | API 503 `generation_pipeline_disabled` before any stage call. |

### 3.4 Identity and binding (ID)

| ID | Scenario | Expected safe result | Pinning test |
| --- | --- | --- | --- |
| ID-01 | The enhancer's candidate ledger, or the caller-enhanced ledger, is passed to acceptance. | Acceptance receives only the original ledger. Its sha256 is equal in the planning and acceptance records. | P `test_acceptance_uses_original_ledger_sha` |
| ID-02 | A verdict from another job, or with another `candidate_request_id`, is spliced into the result. | Rejected (binding by job id, prompt, ledger and references digests). The job ends `failed` with `verdict_binding_mismatch`. | P `test_foreign_verdict_refused` |
| ID-03 | Caps dropped from a verdict, or verdict caps different from the job caps. | Compare the selected verdict's `cap_reasons` with the job's cap set before `completed` (select-accept wiring note `:239`). A mismatch ends `failed`. | P `test_verdict_caps_must_equal_job_caps` |
| ID-04 | Bundle `job_id`, `original_prompt_sha256` or `ledger_sha256` differs from the job's. | Refused before generation. Treated as `retrieval_unavailable` (binding cause), capped. | P `test_bundle_binding_mismatch_capped` |
| ID-05 | A stored bundle is consistently rewritten (N2) and reloaded after a restart or at select. | Re-verified against the stored `service_bundle_bytes` digest. A mismatch is an integrity failure; the job is not served as a pass. | J `test_reloaded_bundle_reverified_n2` |
| ID-06 | The roster order differs from the `image[]` order, or `references_sha256` is computed over allocated rather than sent references. | One ordered tuple is used for compose, generate and acceptance. Pinned by digest equality. | P `test_sent_references_single_source_of_truth` |
| ID-07 | The candidate image is replaced on disk between generation and verification or serving. | Every read re-hashes against the stored sha256. A mismatch is an integrity error. | J `test_artifact_tamper_detected` |
| ID-08 | `POST /select` with a candidate index from another job, an out-of-range index, `true` or `"1"`. | Refused (strict int, owned job, index in the ranked list). Verdicts unchanged. | A `test_select_validation` |
| ID-09 | Manual select of a lower-ranked candidate that did not pass. | The outcome follows that candidate's verdict (not `completed`). The ranked list and verdicts are unchanged. | P `test_manual_choice_never_upgrades` |
| ID-10 | `selection: automatic` profile, but the client posts `/select`. | 409 `manual_selection_not_enabled`. | A `test_select_refused_in_automatic` |
| ID-11 | The generator response reports another model, runtime or generator id than the selected one. | `failed` with `generator_identity_mismatch`. Recorded identity equals the selected entry. | P `test_generator_identity_bound` |
| ID-12 | The caller-enhanced prompt tries to introduce mandatory requirements. | Requirements come only from the original (`requirement_ledger.py:267-316`). Caller keywords are ranked after and are non-mandatory. | P `test_caller_enhanced_never_mandatory` |

### 3.5 Retrieval unavailable versus no match (RT)

| ID | Scenario | Expected safe result | Pinning test |
| --- | --- | --- | --- |
| RT-01 | `client_factory` raises (missing key, TLS file). | `client_setup_failed`, giving `retrieval_unavailable`, capped. | P `test_rt_factory_failure_capped` |
| RT-02 | Client `principal_id` is `correction_retrieval`. | `client_principal_invalid`, capped (`generation_retrieval.py:586`). | P `test_rt_wrong_principal_capped` |
| RT-03 | The service answers with zero matches. | Not capped. Can pass. | P `test_rt_no_match_not_capped` |
| RT-04 | `retrieval.mode: off` (committed profiles). | The orchestrator never calls retrieve (the function raises when off). Text-only, **not capped**, evidence `retrieval_off`. | P `test_rt_mode_off_not_called_not_capped` |
| RT-05 | A generic exception escapes the orchestrator's own wrapper code (for example in `to_thread`). | Mapped to `retrieval_unavailable` (capped), never to "no match". | P `test_rt_unknown_exception_is_unavailable` |
| RT-06 | The bundle expires (`expires_at <= horizon`) before generation starts, for example after a queue wait. | `horizon` is the job deadline (wall clock). Expired at use time gives a capped text-only generation. | P `test_rt_bundle_expired_before_generate` |
| RT-07 | Rights expire or are revoked between retrieval and a later stage. | References are not sent after expiry; the retained bytes are purged (G-4). | J `test_reference_bytes_purged_after_terminal_or_expiry` |

### 3.6 Licence provenance (LC, R-238)

| ID | Scenario | Expected safe result | Pinning test |
| --- | --- | --- | --- |
| LC-01 | Only the user's own references (no duty) are sent. | No licence fields on the result. No generic metadata. | P `test_lc_no_duty_no_metadata` |
| LC-02 | A CC BY-SA reference is sent and used. | The result records the licence id, attribution and ShareAlike duty of that reference, bound to the frozen `policy_id`/`version_id`/`payload_sha256`, not the current registry value. | P `test_lc_duty_recorded_from_frozen_policy` |
| LC-03 | A duty-carrying reference is allocated but dropped (roster over budget, generator limit, index conflict). | Not used by the generator, so no generator-use duty. See Q-2 for the enhancer-only case. | P `test_lc_dropped_reference_adds_nothing` |
| LC-04 | The registry policy changed after retrieval (payload digest differs). | The duty lookup refuses. The result is capped (`licence_provenance_unavailable`) instead of recording a guessed duty. | P `test_lc_policy_digest_mismatch_capped` |
| LC-05 | Two candidates, where only the chosen one was generated with references. | Duties attach per candidate (all candidates of one job share references today, so they are equal). The selected result reports its own. | P `test_lc_duties_per_candidate` |
| LC-06 | Rights stay `index_text` and `use_as_editor_input` for CC BY, BY-SA and CC0. | No new action is introduced. The generator path requires `use_as_editor_input` (`generation_references.py:9`). | P `test_lc_rights_actions_unchanged` |

### 3.7 Escalation budget per job (ES)

| ID | Scenario | Expected safe result | Pinning test |
| --- | --- | --- | --- |
| ES-01 | Every role of a job (planner, caller-enhanced keyword plan, enhancer, generator `enhanced_prompt`, verifier) uses the same `escalation_job_id` = the generation job id. | One id, nothing minted per role (escalation task `:259`). | P `test_one_escalation_job_id_across_roles` (spy on every call) |
| ES-02 | Escalation is composed but the id is missing. | Refused (`prompt_enhancement.py:806` on the branch). The orchestrator never omits it. | P `test_missing_escalation_id_refused` |
| ES-03 | n=2 candidates, the enhancer uses 2 calls and the per-job cap is 3. | The second candidate's verification escalation is refused by the cap. Its local result is kept and it never passes on Claude alone (R-240). See Q-1. | P `test_job_cap_exhaustion_keeps_local_verdict` |
| ES-04 | A local FAIL with a Claude PASS on any check. | Not passed. A disagreement record is stored with the job (R-240). | P `test_escalation_disagreement_never_passes` |
| ES-05 | An idempotent resubmission or a recovered job. | Same job id, so the same escalation budget is used. No fresh cap. | J `test_resubmission_reuses_escalation_budget` |
| ES-06 | Branch `r3-claude-escalation` is not merged when GEN-PIPELINE starts. | Build with escalation not composed. A profile composing escalation for generation is refused until the merge. Never a silent no-id path. | C `test_generation_escalation_requires_merged_wiring` |

### 3.8 Idempotency, restart and recovery (IR)

| ID | Scenario | Expected safe result | Pinning test |
| --- | --- | --- | --- |
| IR-01 | Same key and same request body. | The prior job is returned with the same receipt. No new planner call. | J `test_idempotent_same_request` |
| IR-02 | Same key, different prompt, `n`, `generator_id`, size, seed or caller-enhanced prompt. | 409. `request_sha256` covers every request field plus the resolved `config_sha256`. | J `test_idempotency_conflict[field]` |
| IR-03 | Same key from another actor. | 409 or 404 without leak (correction pattern `correction_jobs.py:695-714`). | J `test_idempotency_cross_actor` |
| IR-04 | A key replayed after the TTL. | A new job (documented). The TTL is configurable and validated. | J `test_idempotency_ttl` |
| IR-05 | A crash in any non-terminal state. | Recovery marks the job `failed` with `interrupted`, keeping stored artifacts as non-result. **No automatic re-run of generator or cloud calls** (no double spend, no seed reuse ambiguity). `awaiting_selection` survives intact. | J `test_recover_interrupted[state]` |
| IR-06 | Crash between the artifact write and the DB commit. | Write to a temp file in the job dir, fsync, rename, then commit the row with the sha256. An orphan file is swept. A row whose file is missing is an integrity error, never served. | J `test_artifact_commit_order` |
| IR-07 | The recovery backlog exceeds its bound. | Bounded pages (as `max_recovery_jobs`). Never refused as a whole. | J `test_recovery_bounded_pages` |
| IR-08 | A profile change between submit and restart (`config_sha256` differs). | The recovered job is not resumed under new settings. It is marked `failed` with `config_changed`. | J `test_recovery_config_changed` |

### 3.9 Platform and paths (PP)

| ID | Scenario | Expected safe result | Pinning test |
| --- | --- | --- | --- |
| PP-01 | The store or artifact directory resolves outside the project root (`..`, absolute path, junction or symlink). | Config refusal after resolve (same as `config.py:7710`). | C `test_generation_store_path_containment` |
| PP-02 | A job id used in file names. | Server-generated lowercase identifier only; never caller text. No case-only collisions on Windows, no reserved names (`CON`, `NUL`). | J `test_job_id_server_generated_safe` |
| PP-03 | On Windows, rename onto an open target fails. | The artifact path is unique per write. No overwrite of a served file. | J `test_artifact_write_never_overwrites` |
| PP-04 | Lock primitives. | Reuse `gpu_lease._lock_file/_unlock_file` adapters. No OS-specific calls in shared logic. | J test runs on both OS in CI (Windows by dispatch) |
| PP-05 | A long path on Windows (deep project root plus job dir). | The path length is checked at config time against a documented bound, or `\\?\` handling is in the adapter. A clear setup error. | C `test_artifact_path_length_bound` |
| PP-06 | No temp file in OS temp. | Temp files under the job dir and the project `.tmp`. Pinned by a monkeypatched `tempfile.gettempdir` sentinel. | J `test_no_os_temp_use` |

### 3.10 Unicode (UN)

| ID | Scenario | Expected safe result | Pinning test |
| --- | --- | --- | --- |
| UN-01 | The same Vietnamese prompt in NFC and in NFD. | The request hash is over the exact UTF-8 bytes (no silent normalization). Two distinct jobs. The planner envelope handles normalization per its contract. | J `test_request_hash_exact_bytes` |
| UN-02 | A prompt with a lone surrogate (Windows argv `surrogateescape`), NUL, bidi override or zero-width characters. | CLI and API refuse a lone surrogate or NUL with a precise code. Others pass to the prompt contract (`build_verified_prompt_envelope`) unchanged. | A/P `test_prompt_code_point_refusals` |
| UN-03 | The CLI on a cp1252 console. | The CLI reads the prompt from `--prompt-file` (UTF-8 strict, BOM refused or stripped explicitly and recorded) or from argv as Unicode. Never a lossy re-encode. | P `test_cli_prompt_file_utf8_strict` |
| UN-04 | An idempotency key with non-ASCII or confusable characters. | Validated identifier charset (ASCII), as correction `_validate_identifier`. | J `test_idempotency_key_charset` |
| UN-05 | Index tokens in full-width digits or Vietnamese words ("ảnh 1", "image １"). | `prompt_conflicts_with_roster` decides. The orchestrator never strips or rewrites the prompt. The R-239 number-word sense stays in the keyword gate. | P `test_index_token_variants_delegate_to_compiler` |

### 3.11 Configuration (CF)

| ID | Scenario | Expected safe result | Pinning test |
| --- | --- | --- | --- |
| CF-01 | Every new setting (`deadlines.job_seconds`, stage seconds, store path, TTL, worker or concurrency limits). | Validated, in `dev.yaml`, `linux-h200.yaml` and `tests/config_factories.py`, each with an override test and a refusal test. | C `test_new_settings_override_and_refusal[path]` |
| CF-02 | Committed profiles. | `generation_pipeline.enabled: false`, `retrieval.mode: off`, `correction.mode: off`. | C `test_committed_profiles_keep_pipeline_off` |
| CF-03 | A standalone `correction` service profile hosts the orchestrator. | `generation_pipeline` is an optional standalone section. Absent means the routes return 404 or 503 and no settings are read. | C `test_standalone_correction_optional_generation_pipeline` |
| CF-04 | A hidden source default for `n`, deadlines or selection. | None: read from settings only. Literal audit table in the task file. | C plus the audit |
| CF-05 | C-01: an external generator registered before an enabled managed one without enhancement evidence. | `ConfigurationError` (kills the `continue` to `return` mutant). | C `test_enhancement_evidence_external_first` |

## 4. Open questions for the user (real ambiguity only)

- **Q-1 (escalation budget with n candidates; same as open escalation Q5, `R3_CLAUDE_ESCALATION_TASK.md:220`).** With the user cap of 3 Claude calls per job, the enhancer can use 2 and verification of 2 candidates needs up to 2 more. Options:
  - Keep one cap per job: later candidates stay on their local verdict (never a pass on Claude alone).
  - Give each role its own job cap.

  Recommendation: keep one cap until the user decides, because it is the conservative option.
- **Q-2 (R-238 "actually used").** A duty-carrying reference that the enhancer VLM saw but the generator did not receive (dropped after enhancement by roster budget or generator limit). Is that "used"? Options:
  - Yes: record the duty, because the reference shaped the prompt.
  - No: record only references sent to the generator.

  Recommendation: record it (over-recording a duty is the safe legal error), labelled `enhancer_only`.

PM decisions (not user questions), proposed defaults:
- PM-1: G-3 source of licence duties. Either extend the generation bundle (re-open GEN-RETRIEVAL, hash-scope change) or use a digest-bound registry lookup. Proposal: extend the bundle, since a frozen value is better than a later lookup.
- PM-2: IR-05, no automatic resume of interrupted jobs in v1.
- PM-3: whether `awaiting_selection` counts against the job deadline. Proposal: no; the wait is bounded only by `selection_deadline_seconds`, and no lease is held while waiting.
- PM-4: G-4, retention and purge of reference bytes and of candidates (TTL setting).
- PM-5: G-9, the aggregate `VerifierMeasurementRecord` (Opus N-2).

## 5. Handoff

- **Current status:** pre-mortem written; no code, tests or commands run. File not staged.
- **What was already done:** integration map at `dac85fb`, ten design gaps (G-1 to G-10), the invariant, and 104 attack rows with pinning tests.
- **What the next agent must do:** Gemini supplement (other family); the implementer turns sections 2 and 3 into a tracked test table in attempt 1 and resolves PM-1 to PM-5 with the PM before coding the affected parts.
- **What must not be repeated:** re-deriving the integration map, unless INT moves past `dac85fb` or the escalation branch merges (then re-check 1.1 rows Keywords, Enhance, Generate, Accept and ES-06).

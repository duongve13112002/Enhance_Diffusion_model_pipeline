> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-METHOD-METRICS: relative count method B/A, per-stage timings, SAM count reuse, method comparison report (R-253; decisions 304, 305)

## Task brief

- **Task name:** R3-METHOD-METRICS
- **Responsible role:** `opus-method-metrics`, tier-3 implementer (`opus-implementer-xhigh`)
- **Task difficulty and assigned model:** high-risk (evidence binding, false-pass gates); Claude Code, Claude Opus 5.5 (`claude-opus-5-5`)
- **Reasoning effort and reason:** xhigh (PM-set; high-risk gate work)
- **Preloaded skills:** none used yet (`config-audit`, `handoff-report` read before handoff)
- **Objective:** decisions 304/305 (R-253): relative count method `sam_cross_check` (B, default) / `unverified` (A); per-stage monotonic timings in hashed job evidence; SAM source count reuse; e2e comparison report per method variant and profile; general speed-versus-certainty method frame.
- **Current status:** attempt 1 complete, awaiting PM review (see Handoff).
- **What was already done:** batch head `8b52790d` (R3-COUNT-READING a3-a5, R3-EDIT-BATCHING, decision 306). Pre-mortem `tasks/R3_METHOD_METRICS_PREMORTEM_GEMINI.md`.
- **Scope and affected files:** see the progress log.
- **Constraints:** do not edit `audit_plan.count_removal_names` or the removal clustering in `observation_audit` (parallel R3-COUNT-SAME-TARGET). No GPU, live SAM/VLM or paid calls; labelled doubles only. PM commits.
- **What must not be repeated:** the a5 T2 cross-check (`count_removal.stored_removal_source`, `removal_attested`) is reused, not duplicated.

### Research required before code

1. Where the a5 relative-COUNT demotion (F1) and F4 refusal live, and what stored SAM evidence exists (answered below).
2. Where a correction job's evidence is hashed (the per-attempt `FINAL_REPORT` artifact, the pipeline result) and how the WP8 report reads it.
3. How SAM is called during a job (support preview, support assembly) and its provenance (model id, revision).
4. `time.monotonic` / `time.perf_counter` semantics (Python docs) for stage durations.
5. Percentile definition for p50/p95 (nearest-rank) and the R-218 false-pass definition (decision 223d).

### Configuration impact

Written before the first code change (Session 1 design, items 1-7):
- New required key `correction.review.relative_count_method` (`sam_cross_check` | `unverified`), no source default, declared in all 12 tracked profiles (B).
- Method B reuses existing validated values only: `correction.support_preview.max_plural_candidates` (query cap + 1), `correction.service.support_timeout_seconds` (bounded by the job deadline), the configured SAM provenance (`segmentation`), `automatic_count_pass` (activation). No new SAM, cache or timeout key.
- Timings: injectable `timing_clock` (default `time.monotonic`); no config key (observation only, never a gate input).
- Report: every material value (latency target, percentile, small-n threshold, run list, warm/cold state, labels) lives in the spec file; example `configs/evaluation/method-comparison-spec.example.json`.
- Frame: labels read existing keys; no new key.

### Fail-closed invariant

A relative COUNT row passes only if all of these hold: method B; mode automatic with `count_verified`; exactly one stored `counted` record in the hash-bound automatic grant for this job, source, requirement and entity (NFKC casefold), source binding without region or removal; that record's M >= 1 equals the verifier's typed SOURCE count; and candidate == M + k, where k is the typed change of the requirement text. Anything else (A, missing/untyped/duplicate value, disagreement, failure status, foreign key) is unverifiable (G17). Timings never enter a gate. A report is either complete over equal prompt sets or refused.

## Progress log

### Session 1 (discovery)

- Read: CLAUDE.md, lessons digest, EDITOR_VLM_RULES, PLATFORM_GPU_RULES, decisions 295-306, R-249/R-252/R-253, R3-COUNT-READING attempt 5.
- a5 state (source-verified):
  - F1: `observation_verify.assemble_verification_payload` (`:598-606`) demotes a SATISFIED relative COUNT row (kind COUNT and in `count_sources`) to UNVERIFIABLE.
  - F4: `candidate_coordinator._count_attested` (`:1561-1564`) returns False for a COUNT whose binding has `source`.
  - T2: `count_removal.stored_removal_source` reads `support_request.evidence.plural_candidates[region].candidate_ids` (SAM M); `removal_attested` requires verifier M == stored M and typed M - k.
  - Relative reading machinery exists: `count_observation.attested_change`, `expected_total`, `CountBound.RELATIVE`; `CountBinding(entities, source=True)` for a relative COUNT (`count_removal._bindings`).
  - Verification rows: `visual_composition._count_fields` sets `count_source` from the binding; `visual_verifier._validate_observation_output` passes `count_sources` to the assembly.
- SAM in a job: `support_preview.create_support_preview` runs one batched SAM request over the plan's EXISTING regions (frozen preview artifact, `FrozenSupportPreview`, bound to job, source, plan, config, policy, SAM request/response digests and `expected_sam_provenance`).
- Next: read the coordinator attempt loop and FINAL_REPORT writer, `wp8_report.py`, the edit-batching settings, `config.py` review section; then write Configuration impact and the invariant.

### Session 1 (design, before code)

Facts found (code inspection, this head):
- Automatic authorization (`correction_review_operator.automatic_authorization`, `:1430-1810`) owns the job's SAM executor and preview; it builds `SupportAssemblyEvidence` (stored in every route authorization, read by F4 as `support_request.evidence`). Authorization bytes: `reviewed_authorizations._encode_authorization` (`:2659`) pops empty optional evidence fields so v2 bytes stay identical (pattern: `relation_envelopes`).
- SAM contracts: `SamQueryResult.status` in detected/not_detected/review_required/resource_limited; `SamProvenance` = backend, repository, revision, transformers version, device, dtype, tf32. Work item builder `support_assembly._sam_work_item` (`:1506`): plural query = `selection all`, `max_candidates = max_plural_candidates + 1`.
- Verifier rows are dumped into the VLM prompt (`visual_verifier.py:1100`), so a SAM reference must never be a row field (independence); it is passed out of band.
- Routes building the verifier: `openai_images_correction_route.py:487`, `gemini_correction_route.py:294` (both hold `authorization.support_request.evidence`).
- Pipeline: every terminal result is built by `correction_pipeline._result` (`:2556`) from `work`; editor `:1286`, technical `:1358-1379`, visual `:1500-1526`; whole check `verify_multipass_whole` (`:1657`); clock injectable (`monotonic`).
- E2E driver rows (`run_generation_e2e.py:811-830`): `status` (job state, `deadline_cancelled_*`, `deadline_not_terminal_*`, `evidence_incomplete`, `service_error`, `submit_refused`, `skipped_*`), `driver_wall_seconds`, `pipeline_passed`; `environment.json` has `runtime_config_sha256`, `gpu`; `plan.json` has the cases.
- R-218 rates: reuse `verifier_switch.VerifierMeasurementRecord` + `switch_report` (cannot_judge excluded from both denominators).

Design (decided; deviations from the pre-mortem marked D):
1. Config `correction.review.relative_count_method: sam_cross_check | unverified`, required (no default) in every profile with `correction`; tracked production profiles `sam_cross_check`; `unverified` only in an evaluation example. D (4.2): no runtime refusal of `unverified` (the user wants both runnable on VastAI/server); a tracked-profile test pins B instead.
2. Method B SAM source count runs at automatic authorization only when mode automatic, `automatic_count_pass: count_verified`, method B and the plan has a relative COUNT binding with exactly one bound entity. One batched SAM request (`selection all`, cap + 1), provenance must equal the expected SAM provenance. Record `CountSourceRecord` in `SupportAssemblyEvidence.count_sources` (omitted from bytes when empty): job, source sha, requirement id, entity text, SAM provenance, response sha, status, count (None unless clean), `reused`, elapsed seconds. Reuse only from an EXISTING plural preview region of the same evidence (same SAM call, no selector box, folded sam_text == folded entity text) or a stored record of the same job with an equal key (job, source sha, requirement id, folded entity, full SAM provenance).
3. F1 lift: `assemble_verification_payload(count_source_references=...)` lifts the demotion only when reference >= 1, equals the verifier's SOURCE count and `count_check_status` stayed SATISFIED (typed, MATCH, observed == M + k). References come out of band from the route (method B only), never in the VLM prompt.
4. F4: `_count_attested` replaces `if binding.source: return False` with a stored-record check (method B, record key matches job/source/requirement/entity/provenance, count >= 1, verifier M == record M, `attested_change == application_change`).
5. Timings: `StageTiming(stage, seconds, outcome)` collected on `work` per run; `_result` attaches them; coordinator summary includes them when present (hash-bound by `result_sha256`). Never a gate input.
6. Report: pure `method_comparison.py` + script; spec file carries the latency target, small-n threshold, declared warm/cold state, runs, optional labels.
7. Frame: method labels derived from existing validated settings (no duplicate keys); whole-only batching verification is a gate relaxation, listed for a user decision, not implemented.

### Session 2 progress (handoff note)

Done:
- `config.py` `CorrectionReviewSettings.relative_count_method` (required Literal); key added to all 12 tracked profiles (B), with the commented method-A note in `configs/services/correction.example.yaml`; `tests/unit/test_reviewed_placement.py:330` declares it.
- New `src/image_correction/count_source.py`: `CountSourceRecord` (strict, status/provenance/count coherence), `folded`, `relative_targets`/`plan_relative_targets`, `reusable` (full key: job, source sha, requirement id, folded entity, full SAM provenance; answered counts only), `run_count_sources` (one batched SAM call, cap+1, every failure a record, never raises for a SAM outcome), `cross_check_attests` (pure invariant), `relative_attested` (F1/F4 shared), `count_source_references` (F1 references), `stored_records`/`stored_count_source` (F4; automatic reviewer only).
- Design change vs item 2: reuse is from stored records of the same job only (earlier grants of the job); preview-region reuse is not implemented (preview queries may carry selector boxes and differ in semantics); one authorization call counts once for all its route grants.

Next (in order): SupportAssemblyEvidence.count_sources + `_owned_approval` + wire/encode/decode; operator call after the preview (not on resume; prior records from existing grants of the job); F1 lift in `assemble_verification_payload` + `VisualVerificationRequest.count_source_references` + `_validate_observation_output` + `PipelineVisualVerifier`/factory + both routes; F4 in `_count_attested`; coordinator settings (`relative_count_method`, safety-bound default `unverified`) + builder; pipeline `StageTiming`; summary keys; method labels; report module + script + spec example; tests; checks; docs.

### Session 3 progress (handoff note)

Done (code, untested beyond an import check):
- `count_observation.cross_check_attests` (pure invariant, in `__all__`); `count_source` imports it (no duplicate); `_bound_record` also requires `region_id is None`; new `request_count_source_references(method, support)` (route helper; job/source from the request and plan, never from records).
- `SupportAssemblyEvidence.count_sources` + `_owned_approval` + wire encode (pop when empty) / decode (present-but-empty or v1 refused); operator `_relative_count_sources` after the preview (automatic, method B, `count_verified`, not on resume).
- F1: `observation_verify.assemble_verification_payload(count_source_references=)` lift; `visual_verifier.VerificationCountSource` + `VisualVerificationRequest.count_source_references` (excluded when empty; validated: unique, relative COUNT rows only) passed in `_validate_observation_output`; `PipelineVisualVerifier(count_source_references=)` applies it via `updates`; factory param; both routes pass `request_count_source_references(correction.review.relative_count_method, authorization.support_request)`.
- F4: `_count_attested` relative branch (method B only; `stored_count_source` with job id, stored plan provenance `source_sha256` which must equal `visual.provenance.source_sha256`; `relative_attested`; SOURCE_REVISIONS required when relatives exist; relatives count as COUNT ids for the content-edit rule). `CandidateCoordinatorSettings.relative_count_method="unverified"` (safety-bound, validated) + builder maps the config.
- PM decision pending user review: B runs only with `automatic_count_pass: count_verified` (no committed profile sets it), so production relative COUNT stays unverifiable until that route qualification is declared; evaluation variant profiles set it.

Next: pipeline `StageTiming` (private `_stage_timings` list on `work`, reset in `run`/`verify_multipass_whole`, attached in `_result`; wraps editor/technical/visual/whole); coordinator summary keys; method labels; report module + script + spec; tests (new `tests/unit/test_relative_count_method.py`, reuse helpers from `test_count_attestation.py`/`test_count_relative.py`); checks; docs.

### Session 4 progress (handoff note)

Done:
- Pipeline timings (`correction_pipeline.py`): `TimedStage` literal (editor, technical_verify, composite_verify, visual_verify, whole_technical_verify, whole_visual_verify), `StageTiming(stage, seconds>=0 finite, outcome completed|failed|timed_out)`, module ContextVar `_STAGE_TIMINGS` (not a `work` attribute: `work` is copied), `CorrectionPipelineResult.stage_timings` (max 32, excluded when empty), `_result` attaches the current list; `run` = ContextVar wrapper over `_run`; `verify_multipass_whole` = wrapper over `_verify_multipass_whole` returning ONLY the whole check's own timings (design change: not seeded, so no double count); `timing_clock` constructor param (default `time.monotonic`, separate from the deadline `monotonic`); `_timed(stage)` context manager (finally; TimeoutError -> timed_out; a non-finite/negative reading records nothing via `_stage_seconds`); composite timing is inside `_verify_composite_final` (it swallows verifier errors). Claim calls are outside the timed block.
- `attempt_stage_timings(result)`: each stage call once with scope `attempt` / `pass-N` / `round-N` (nested `/`) / `whole`; a chain top-level contributes only whole_* stages (it copies its terminal); final verifications are not read. Coordinator `_result_summary(nested=)`: top-level `stage_timings` list `{scope, stage, seconds, outcome}`, present only when non-empty (bound by `result_sha256`).
- Hash scopes: `count_source.py` added to the 4 manifests (flux2_private_http, gemini_reference_smoke, images_edit_served_evidence, qwen21_qualification). Depth inventory: 2 rows added (`correction_review_operator._relative_count_sources` loads_bounded; `count_source.stored_records` validate_json_bounded), BOUNDED. `test_reviewed_authorization_bindings` inventory lists `count_sources`.
- Focused suites green (pipeline, coordinator, count attestation/relative: 491; verifier/observation/authorizations/support/operator/routes/multipass/rounds/batching/config profiles: 1456 + fixed inventory).
- Pending: golden digests (9 profiles) re-pin after the last config change.

Next: method labels (`method_comparison.method_labels(resolved)`: relative_count_method, automatic_count_pass, automatic_global_pass, edit_batching mode, execution.max_edit_rounds, vision thinking, claude escalation; "absent" when the block is missing) -> e2e `environment_document` `methods` key; `method_comparison.py` report (input: e2e run dirs `environment.json`, `plan.json`, `<case>/terminal.json` with `status`, `pipeline_passed`, `driver_wall_seconds`; group by labels + runtime sha + gpu + declared warm/cold; nearest-rank p50/p95 over all non-skipped jobs incl. failed/timed-out; refuse unequal (case_id, prompt sha) sets; small-n warning; latency target from spec); script `scripts/r3_e2e/method_comparison_report.py`; spec `configs/evaluation/method-comparison.example.yaml`; tests; golden re-pin; checks; docs; task file sections.

### Session 5 progress (handoff note)

Done (code, untested except a label probe on dev/h200/r3-gen-8gb-correction):
- New `src/image_correction/method_comparison.py`: `METHOD_SETTINGS` inventory (12 labels read from existing keys: relative_count_method, automatic_count_pass, automatic_global_pass, edit_batching, execution_max_edit_rounds, generation_correction, generation_correction_max_edit_rounds, count_reseed, identity_metric, reference_verification, verifier_thinking, claude_escalation; `absent` = block missing, `unset` = null), `GATE_RELAXING_CANDIDATES` (whole-only batching verification, user decision), `method_labels(RuntimeSettings)`; report: `STATUS_CLASSES` closed allowlist (passed/unverified/failed/timed_out/unmeasured), `read_spec` (configs|runs, `method-comparison-spec/1`), `load_run` (runs/ only; environment `methods` required, http needs `profile_digest_match`; plan cases; run-summary without `incomplete`; run dir == output_root/run_id; rows == plan case ids in order; `completed` needs `pipeline_passed: true`; labels file `method-comparison-labels/1` bound to run_id + plan_sha256, runs|data), `nearest_rank`, `target_verdict` (timed-out walls = lower bounds; worst case inf; any unmeasured -> not_comparable), `_false_pass` (switch_report numbers only when every pass labelled), `comparison_report` (unequal_prompt_sets, method_label_conflict, groups by methods+runtime sha+gpu+state, warnings small_n/censored_latency/gpu_unknown/mixed_gpu/mixed_state/job_deadline_differs/same_methods_different_config), `render_markdown`, `build_report`.
- Driver `scripts/r3_e2e/run_generation_e2e.py`: `environment_document(methods=)` + `run_live` computes `method_labels(resolved.settings)` (both modes). Tests `_wire` patch `drv.method_labels` (labelled double `METHODS_DOUBLE`) + assertions in driver/http tests.
- CLI `scripts/r3_e2e/method_comparison_report.py` (--project-root/--spec/--output; output dir under runs/ create-only, report.json + report.md; exit 0/2). Spec example `configs/evaluation/method-comparison-spec.example.json` (40 s / p95 / small n 20; decision 283).
- Depth inventory row `method_comparison._read_document` (BOUNDED); depth_diff clean.
- Decisions: stage attribution is NOT in the e2e report (correction FINAL_REPORT timings are in the correction store; generation record carries only correction job id/result sha) -> deviation 5.4, follow-up. No tracked variant profiles (2455-line duplicate); variants = git-ignored `configs/evaluation/*.local.yaml` copies + override tests (PM decision pending).

Next: tests (`tests/unit/test_method_comparison.py`, `tests/unit/test_relative_count_method.py`, `tests/unit/test_stage_timings.py`; helpers in `tests/unit/test_count_relative.py` (`relative`, `edit_request`, `ADD_MORE`) and `test_count_attestation.py`), golden re-pin, focused runs, hash-scope/depth/golden, mutants, lint/type once, docs, task-file sections (Configuration impact, Research evidence, audit, literals, not_run, four labels).

### Session 6 progress (handoff note)

- Fix: `candidate_coordinator._count_attested` duplicate COUNT id check now uses `bound` (covers relative ids too; was `texts` only).
- Verified: SAM adapter marks a query `review_required` when detections exceed `max_candidates` (`sam3_adapter.py:518`), so cap 128 (config max) cannot report a truncated count as `counted`.
- Test plan (writing now): `tests/unit/test_relative_count_method.py` (config required/override/profiles; `cross_check_attests` + `relative_attested` Hypothesis; `CountSourceRecord` coherence; `run_count_sources` with a SAM double built from `tests.unit.test_support_preview_operator.SamDouble`-style candidates and `tests.unit.test_reviewed_fork.SAM` provenance; `reusable` Hypothesis; F1 via `test_count_relative.assemble_source`/`source_reply`/`ADD_MORE`; F4 via `test_count_attestation.counted_result`/`count_plan` with own payload builder adding `reviewed_plan.provenance.source_sha256` and evidence `{reviewed_by: automatic-mode, source_sha256, count_sources}`; mint integration via `test_automatic_mint.planned`/`mint` with `operator_module.plan_relative_targets` patched; real relative plan = `test_count_removal.count_plan(t1_ledger(prompt, "add two more cups"), prompt)`), `tests/unit/test_stage_timings.py` (pipeline via `test_correction_pipeline.pipeline_input/editor_result/technical_report/visual_report`, scripted `timing_clock`), `tests/unit/test_method_comparison.py`.
- Then: golden re-pin, focused runs, hash-scope/depth/golden, mutants, lint/type once, docs, task-file sections.

### Session 7 progress (handoff note)

- Done: `tests/unit/test_stage_timings.py` (22 passed); `tests/unit/test_method_comparison.py` (93 passed).
- Defect found by the comparison tests and fixed: `ComparisonSpec.runs` (strict model) refused a JSON array, so every spec, the tracked example included, was `spec_invalid`. Now `Field(..., strict=False)` on that tuple only; run items stay strict (probe: int/bytes/extra/str runs refused). Tests added to `test_an_invalid_spec_is_refused`.
- Writing now: `tests/unit/test_relative_count_method.py` per the Session 6 plan. Key facts: F4 relative branch needs `automatic_settings(SERVICE, automatic_count_pass="count_verified", relative_count_method="sam_cross_check")`, payload with `reviewed_plan.provenance.source_sha256 == visual.provenance.source_sha256`, evidence `{reviewed_by: "automatic-mode", source_sha256, count_sources:[record dumps]}`, record `job_id` == coordinator job id, V06 provenance. Mint: `automatic_fixture` then wrap `fork_module._resolved` to set `automatic_count_pass: count_verified`; patch `operator_module.plan_relative_targets`; `resumed` mint (every grant exists) skips SAM count; reuse only on a partial resume. Codec: `reviewed_authorizations._decode_authorization` refuses a present empty `count_sources` or a v1 grant carrying it.
- Then: golden re-pin, focused runs, hash-scope/depth/golden, mutants, lint/type once, docs, task-file sections.

### Session 8 progress (handoff note)

- Done: `tests/unit/test_relative_count_method.py` (151 passed). Test-side corrections only: strict float accepts an int duration; SAM contract forbids an empty `review_required`; a merged COUNT row is refused by the input contract; codec refusals assert the `count source records` cause.
- Next: golden re-pin, focused suites changed since session 4 (count attestation, e2e driver/http, automatic mint), hash-scope/depth/golden, mutants, lint/type once, docs, task-file sections.
- Done after that: golden 9 digests re-pinned (only change: the new key; 11 passed); golden+hash-scope+depth+count attestation+driver+http+claude budget+automatic mint: 681 passed before re-pin. Mutants M1-M10 all killed (scratch copy `.tmp/r3-method-metrics/mut`, runner `mutate.py`; rc 2 = xdist `-x` interrupt with "1 failed"). Lint: ruff/format/flake8 findings fixed (format of own hunks, I001, RUF100, RUF001 escapes, SIM105, E501); final `ruff format --check`: "28 files already formatted". mypy win32+linux found `correction_review_operator._relative_count_sources` `composition.resolved` typed `object`: fixed with the module's isinstance + `OperatorReviewError` convention, test added; mypy "Success: no issues found in 282 source files" both. Post-fix focused run: 415 passed.
- Stale set: every hash-scoped manifest (flux2_private_http, gemini_reference_smoke, images_edit_served_evidence micro-batch/capacity-one/global-edit, qwen21_qualification HTTP) contains 17 changed files; all 12 profile digests change.
- Docs done: `configs/README.md` row, `scripts/r3_e2e/README.md` (methods + report section), `docs/note/R3-method-metrics.md` + index, `implementation-notes.md` entry. Self-review literal sweep: `count_source` SAM timeout `600.0` named `_SAM_REQUEST_TIMEOUT_MAX` (protocol-bound); 152 passed after.

## Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| 1. F1/F4 location, stored SAM evidence | `observation_verify.py`, `candidate_coordinator.py`, `count_removal.py` at `8b52790d` | raw | F1 demotion in `assemble_verification_payload`; F4 `_count_attested`; no id-bound stored SOURCE count for relative rows before this task | source-verified |
| 2. Where job evidence is hashed | `candidate_coordinator._result_summary`, FINAL_REPORT artifact | raw | Attempt summary bytes are digested as `result_sha256`; timings added there are bound | source-verified |
| 3. SAM in a job, provenance | `support_preview.py`, `sam3_contracts.py`, `sam3_adapter.py:518` | raw | One batched preview call; `SamProvenance` (pinned revision literal, device, dtype, tf32); over-cap detections become `review_required` | source-verified |
| 4. Monotonic clock | Python 3.12 `time` docs; `time.get_clock_info` on 3.12.10 win32 | raw + experiment | Not adjustable, differences only; Windows `GetTickCount64` 15.625 ms resolution (seconds-scale stages: negligible) | documented / experiment |
| 5. Percentile, R-218 | `verifier_switch.switch_report`; decision 223d; `tasks/REQUIREMENTS.md` R-218 | raw | Nearest rank (ceil(p n / 100)); false pass per automatic pass and per prompt, `cannot_judge` excluded | source-verified |
| Pydantic strict tuple/float | Pydantic 2.13.5 (venv) | experiment | Strict refuses a list for a tuple field; strict float accepts int | experiment |

Note: [docs/note/R3-method-metrics.md](../docs/note/R3-method-metrics.md).

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Relative COUNT method | `correction.review.relative_count_method` | required Literal | all 12 tracked profiles (B); A note in `services/correction.example.yaml` | `test_a_method_override_reaches_the_coordinator[unverified]`, `test_the_method_is_required_never_a_hidden_default`, `test_an_unknown_method_is_refused_by_the_config` | configurable |
| Method B activation | `correction.review.automatic_count_pass` (existing) | existing Literal | none sets `count_verified` (PM decision pending) | `test_method_b_stores_one_sam_count_in_the_hash_bound_grant` (on), `test_method_a_and_an_unqualified_route_spend_no_sam_count` (off) | configurable |
| SAM count cap | `correction.support_preview.max_plural_candidates` (existing) + 1, max 128 | existing; `ValueError` on invalid | profiles | `test_the_protocol_cap_bounds_the_query_and_a_cap_detection_counts`, `test_an_invalid_cap_is_a_setup_error` | configurable (+1 safety-bound, 128 protocol-bound) |
| SAM count timeout | `correction.service.support_timeout_seconds` (existing), min job deadline, max 600 | existing | profiles | `test_the_call_never_outlives_the_job_deadline`, `test_no_pinned_sam_or_no_time_left_is_unavailable_without_a_call` | configurable (600 protocol-bound) |
| SAM identity | `segmentation` provenance (existing) | equality per response | profiles | `test_another_sam_build_is_a_provenance_mismatch` | artifact-bound |
| Reuse key | none (job, source sha, requirement, folded entity, full provenance) | `reusable` | n/a | `test_property_a_record_is_reused_only_for_its_whole_key`, `test_any_other_key_asks_sam_again` | safety-bound |
| Coordinator default without runtime mapping | `CandidateCoordinatorSettings.relative_count_method="unverified"` | validated | builder maps config | `test_the_coordinator_default_is_the_safe_method`, `test_the_coordinator_refuses_an_unknown_method` | safety-bound |
| Stage timing clock | `CorrectionPipeline(timing_clock=)` default `time.monotonic` | finite, non-negative durations only | n/a | `test_stage_durations_use_a_monotonic_clock_and_never_wall_time`, `test_a_clock_reading_without_a_finite_duration_records_nothing` | safety-bound |
| Report target, percentile, small n, runs, state, labels | spec `method-comparison-spec/1` | strict model (target 0..86400, percentile 50/95, small n 1..10000, 1..64 runs) | `configs/evaluation/method-comparison-spec.example.json` (40 s, p95, 20) | `test_the_latency_target_comes_from_the_spec` (4.1), `test_an_invalid_spec_is_refused`, `test_the_tracked_spec_example_is_valid` | configurable (bounds protocol-bound) |
| Report paths | `--spec` (configs/runs), `--output` (new folder under runs) | `ProjectPaths` containment, create-only | README | `test_the_cli_refuses_an_output_outside_runs`, spec/labels/run path refusals | safety-bound |

Retained literals (changed path): schema ids `count-source-v1`, `method-comparison-*/1`, `r3-e2e-generation-plan/1`, `ABSENT`/`UNSET`, status allowlist, `TimedStage` names, request id `count-source-{digest[:24]}`, `selection="all"`, query/text/timeout/run/document byte limits, max 32 timings, CLI exits 0/2: protocol-bound. `max(0.0, elapsed)`, cap + 1, method A default, monotonic default: safety-bound. Pinned SAM revision: artifact-bound. Test doubles (`ScriptedSam`, `Clock`, `SamDouble`, scripted clocks, labelled compositions): test-only. Defects: none open.

## Pre-mortem coverage (tracked tests)

| Item | Test or deviation |
|---|---|
| 1.1 | `test_the_summary_binds_the_timings_into_the_result_digest` |
| 1.2 | driver AST test (`method_labels(resolved.settings)`), `method_label_conflict`, missing/extra label refusals (`test_method_comparison.py`) |
| 1.3 | `test_property_a_record_is_reused_only_for_its_whole_key`, `test_any_other_key_asks_sam_again` |
| 1.4 | `another_sam_build` reuse case, `test_another_sam_build_is_a_provenance_mismatch`; revision pinned by literal |
| 1.5 | GPU partition + `mixed_gpu` warning tests (deviation: partition and warn, not refuse; groups never mix GPUs) |
| 2.1-2.6 | `test_a_relative_reading_attests_only_the_typed_cross_checked_target`, both Hypothesis properties, F1 `test_the_sam_count_lifts_only_an_agreeing_typed_relative_row`, F4 `test_any_doubt_keeps_the_relative_count_at_g17` (18 cases) |
| 3.1, 3.2, 3.4, 3.5 | `small_n`, censored examples + p95 property, unequal prompt sets, R-218 (0.10 / 0.02, `cannot_judge` excluded) |
| 3.3 | declared warm/cold partition + `mixed_state` (deviation: stage timings do not split model load from compute; residual) |
| 4.1 | required-key test, all tracked profiles, target from spec |
| 4.2 | deviation (decision 304: both runnable); tracked profiles pinned to B |
| 4.3 | method B owns no parameters (nothing incoherent); A/unqualified spends no SAM call |
| 5.1, 5.3 | AST monotonic test; timed-out stage records 10.5 s `timed_out` |
| 5.2, 5.4 | deviation: call wall time includes queue/GPU wait; no conservation law; the report's latency is the driver's end-to-end wall time, so overhead cannot hide a missed target; stage attribution in the report is a follow-up |
| 6.1, 6.2 | inventory test; whole-only batching listed in `GATE_RELAXING_CANDIDATES`, not implemented |

## Checks (attempt 1)

Command pattern: `. .tmp/r3-method-metrics/env.sh && $SLOT $PY -m pytest -o pythonpath=$W/src -p no:cacheprovider --basetemp=$W/.tmp/r3-method-metrics/bt -q [-n 2] <tests>`; `env.sh` (deleted at cleanup) set `W` (worktree), `PY` (canonical `.venv` python), `SLOT` (`test_slot.py` limiter), `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1` and `TEMP`/`TMP` under `.tmp/r3-method-metrics/tmp`.
- New: `test_relative_count_method.py` 152, `test_method_comparison.py` 93, `test_stage_timings.py` 22 passed.
- Golden/hash-scope/depth (`test_auto_reference_off_golden`, `test_evidence_hash_scopes`, `test_json_depth`, `test_r3_depth_attempt2/3`) + count attestation + driver + http + Claude budget + automatic mint: 681 passed, 9 golden digests failed as expected, re-pinned, 11 passed. After lint/type fixes: 415 passed (new files, mint, count attestation).
- Final bytes, 35 focused files (pipeline, coordinator, count relative/observation/removal, verifier, observation, authorizations + bindings, support, operator, routes, multipass, rounds, batching, config and profile suites, hash scopes): 1922 passed, 24 skipped (pre-existing: 23 `test_wp12_a2_profiles` "profile has no editor section", 1 `test_noncomposable_profiles` empty parameter set). Earlier run on pre-fix bytes: 1 failed (binding inventory, then fixed), 1456 passed.
- `ruff check`, `ruff format --check` ("28 files already formatted"), `flake8`: clean on the 28 changed Python files. `mypy` (strict, `src/image_correction` + both scripts) win32 and linux: "Success: no issues found in 282 source files".

## Mutants (scratch copy, focused tests, `-n 2`)

| ID | Mutation | Result |
|---|---|---|
| M1 | `cross_check_attests`: drop SAM == verifier M | killed |
| M2 | SAM query cap + 1 removed | killed |
| M3 | reuse ignores SAM provenance | killed |
| M4 | `relative_attested` ignores the method | killed |
| M5 | F4 ignores plan source != visual source | killed |
| M6 | `stored_count_source` ignores the reviewer | killed |
| M7 | codec accepts `count_sources` in a v1 grant | killed |
| M8 | nearest rank `ceil` -> `floor` | killed |
| M9 | percentiles over passed jobs only | killed |
| M10 | negative stage duration accepted | killed |

## not_run

- Live SAM, VLM, GPU, H200 timing, paid calls: out of scope (brief).
- Full suite: worktree rule (Ubuntu CI is canonical).
- Second run of the golden/depth batch after the lint/type fixes: not run, superseded (fixes touch no profile, digest or parse site; the new-file, mint and count runs cover them).
- Windows/Ubuntu CI dispatch: PM.

## Stale evidence

Changed hash-scoped files (17, incl. `count_source.py`) are in every manifest: `flux2_private_http.IMPLEMENTATION_FILES`, `gemini_reference_smoke.IMPLEMENTATION_FILES`, `images_edit_served_evidence.{MICRO_BATCH,CAPACITY_ONE,GLOBAL_EDIT}_IMPLEMENTATION_FILES`, `qwen21_qualification.HTTP_IMPLEMENTATION_FILES`; all 12 tracked profile digests change. Every report bound to them is stale until requalification.

## Attempt 2 (`opus-method-metrics-a2`; review RETURN P2 + P3 x2 + edit-flow residual)

### Session 1 progress (handoff note)

Design decided (code inspection at `d66ee723`):
- F1 (P2, class fix): `target_verdict` evaluates two populations. R-249 scope = `passed` jobs (exact walls; extra-round passes included, so conservative) with timed-out jobs added as +inf for the worst case (a timed-out job may be a normal-path job cut by the deadline; fast failures must not dilute it). All jobs = every job that ran (timed-out = lower bound / +inf). Combined verdict: `met` only if both `met`; `not_met` if either `not_met`; else `undetermined`; `not_comparable` when a job never ran. No passing job and no timed-out job: R-249 scope `undetermined`. Latency block and `small_n` per population; rates stay a partition over every planned job (documented).
- F3: identity-judge calls in `reference_pass_execution.py` get a `TimedStage` (read the code first).
- F4 (edit flow): extend `run_generation_e2e.py` with plan schema `r3-e2e-edit-plan/1` (closed keys: generation plan keys minus `gemini_success_budget`, plus `provider_profile_id`, `request_policy` = every `CorrectionPolicy` field, closed; cases `case_id`, `prompt`, `source_image` (under data/runs), `source_sha256`). Edit service adapter over the in-process correction composition (`correction_production_from_settings(resolved).app`, its lifespan, `app.state.correction_dispatcher.submit(envelope, source, actor)`, store polling, cancel), pass read from the `AUTOMATIC_DISPOSITION` artifact exactly as `generation_correction.InProcessGenerationCorrector._verified_pass` (factor to a shared function). `allow_cloud` must be false (safety-bound: the driver cannot budget paid edit calls). Same evidence files (`environment.json` + `methods`, `plan.json`, `run-summary.json`, per-case `terminal.json`). `method_comparison` accepts both plan schemas; edit case identity adds source sha, provider profile and policy.
- CPU proof: labelled double edit backend whose outcome comes from the real `count_source.relative_attested`/`cross_check_attests` for the profile's method: A run -> `completed_unverified`, B run -> `completed`; report: two groups, `varying_labels` has `relative_count_method`.

Next: implement F1/F2 in `method_comparison.py` + tests; F3; F4 driver + adapter + tests; checks; docs.

### Session 2 progress (handoff note)

- Done F1: `method_comparison.py` `PopulationCheck`/`TargetCheck`, `_normal_path`/`_all_jobs`/`_walls`; `latency` = `{passed, all_jobs}` (each measured/p50/p95/small_n/lower_bound); `target` = verdict + `normal_path` + `all_jobs` documents; `small_n` warnings carry `population`; markdown columns; docstring. Tests updated + regression `test_fast_failures_never_lower_the_normal_path_percentile` + brute-force property oracle (`itertools.product` over censored outcomes). 94 passed.
- Done F3 (class fix at the root, not only multipass): `auto_reference_execution.finalize_auto_reference_result` times the judge calls with a new `timing_clock` kwarg (sum = one `identity_verify` `StageTiming`; outcome first non-completed; nothing on a non-finite reading); covers multipass passes + finals and the Gemini/OpenAI single-pass routes. `TimedStage` + `identity_verify`; `attempt_stage_timings` reads `final-N` identity stages. Tests in `test_auto_reference_execution.py` (parametrized) and `test_stage_timings.py`. 45 passed.
- F4 decision: reuse `run_plan`/`_run_cases`/`_summary`; `RunPlan.edit` settings + `EditCaseSpec`; `_run_case` dispatches to `_run_edit_case` with an `EditServiceLike` (runtime-checkable) service; adapter over `correction_production_from_settings`. Keep driver status strings in `STATUS_CLASSES` exact (no new `skipped_*`).
- Env script: `.tmp/r3-method-metrics/env.sh` (source it; `$SLOT $PY -m pytest -o pythonpath=$W/src ...`).

### Session 3 progress (handoff note)

- F4 design fixed (no code yet at this note):
  - Plan `r3-e2e-edit-plan/1`: closed keys = generation plan keys minus `gemini_success_budget` plus `provider_profile_id`, `policy`; `policy` = every `CorrectionPolicy` field except the three `Literal[False]` invariants, validated by `CorrectionPolicy`; `allow_cloud` must be false (`plan_cloud_edit_unsupported`, safety-bound: no paid-edit budget guard). Cases `{case_id, prompt, source_image, source_sha256}`; source under `data/` or `runs/`, digest-checked at plan read (`plan_source_digest_mismatch`).
  - `parse_plan` dispatches on `schema == EDIT_PLAN_SCHEMA` before its key check (generation behaviour unchanged). `RunPlan.edit: EditRequestSettings | None = None`; `EditCaseSpec` with `ClassVar` `n=None`, `allow_cloud=False`.
  - `EditServiceLike` (runtime-checkable: `submit_edit`, `get`, `cancel`, `outputs`); `_await_job` made generic (PEP 695 protocol `_Poller[J]`); `_run_edit_case` writes job.json/terminal.json/timing.json (FINAL_REPORT `stage_timings`)/calls.json; `completed` without a verified automatic pass → `evidence_incomplete`.
  - Real adapter `CorrectionEditService` in new module `src/image_correction/edit_e2e_service.py` (outside evidence scopes): enters `composition.app.router.lifespan_context`, `dispatcher.submit`, polls `store.get_job`, cancel with etag retry, `created is False` → refusal `edit_job_exists`; pass via module-level `verified_automatic_pass`/`automatic_cap_reasons` factored from `generation_correction.py` (behaviour identical).
  - `run_live`: edit plan → in-process only (`--service-client` refused `edit_plan_needs_in_process`), profile with enabled generation pipeline refused, `review.mode != automatic` refused.
  - `STATUS_CLASSES` += three review pauses → `unverified`; `method_comparison` accepts both schemas, `CaseIdentity.edit` digest (source sha, provider profile, policy), report `prompt_set.flow`.
  - CPU proof: labelled double `EditServiceLike` deciding with real `relative_attested` per profile method; A → `completed_unverified`, B → `completed`.

### Session 4 progress (handoff note)

- Written, not yet run or linted:
  - `generation_correction.py`: module-level `verified_automatic_pass`/`automatic_cap_reasons` (bodies unchanged; `_outcome` calls them).
  - New `edit_e2e_service.py`: `EditRefusedError` (proven refusal), `EditServiceError` (`edit_submission_ambiguous`, `edit_job_missing`, `correction_service_disabled`), dataclasses, and `CorrectionEditService(composition, max_source_bytes, max_source_pixels)` with `from_resolved`, `start`/`aclose`, `submit_edit`, `get`, `cancel` (3 etag retries), `outputs`. Heavy imports (correction_runtime, correction_jobs_api, generation_correction, correction_production) are late, so the module adds about 0 modules to the driver import.
  - Driver: `EDIT_PLAN_SCHEMA`, edit key sets, `MAX_SOURCE_BYTES`, `_REGISTRY_ID`, `EditCaseSpec`, `RunPlan.edit`, `_JobLike`/`_Poller`, `EditServiceLike`, `_case_text`/`_parse_edit_case`/`_parse_edit_settings`/`_plan_names`/`_plan_cases`/`_PlanNumbers`. `read_plan` checks each source (`plan_source_*`). `read_source`, generic `_await_job`, `edit_job_document`, `_write_edit_images`, `_service_error`, `_run_edit_case`. `run_plan` refuses `plan_service_mismatch`; `_run_cases` dispatches (new `paths` kwarg); `_case_document`/`_plan_document` cover both schemas.
- Next:
  - `run_live` edit branch: keep one `method_labels(resolved.settings)` call (AST test); compute `methods` before branching.
  - `STATUS_CLASSES` gets the three pauses (`unverified`); allowlist test.
  - `method_comparison` handles both schemas.
  - Example plan, tests, F2 README, checks, mutants, docs, Attempt 2 section and Handoff.

### Session 5 progress (attempt 2, handoff note)

- Done since session 4: `run_live` edit branch (`_require_edit_profile`, `_run_edit_live`, `_claude_counter`); `STATUS_CLASSES` pauses; `method_comparison` edit schema (`CaseIdentity.edit`, `prompt_set.flow`); adapter hardening (`_owned_job`: store errors → `edit_job_unreadable`; cancel store/runtime/auth errors → `edit_cancel_failed`; ambiguity check store error → `edit_submission_ambiguous`); broadened `EditServiceError` docstring.
- Tests written, not yet run: `test_method_comparison.py` (allowlist + 7 edit-flow tests), new `tests/unit/test_r3_e2e_edit_driver.py` (plan parse/refusals, read_plan sources, A-vs-B proof incl. comparison report verdicts B `met` / A `undetermined`, run refusals, deadlines, pauses, live wiring).
- Next: `tests/unit/test_edit_e2e_service.py` (adapter doubles: store, dispatcher, runtime with async `close`), example `configs/evaluation/r3-e2e-edit-plan.example.json` (zero digests, defaults policy), method_comparison module docstring, F2 README, run checks once, ≤8 mutants, docs, Attempt 2 section, Handoff, cleanup `.tmp/r3-method-metrics/`.

### Session 6 progress (attempt 2, handoff note)

- Done: `test_edit_e2e_service.py`, example plan, docstring, README F2 and edit flow, note and index, implementation notes, Attempt 2 result section (below). Lint and mypy are clean on the final code bytes.
- Focused run (52 modules): 1 failed, 4091 passed. The failure is `test_json_depth::test_closed_capability_inventory`: the new `edit_e2e_service._read_outputs` row, plus `generation_correction` rows renamed `verified_automatic_pass`/`automatic_cap_reasons`. Fixed by regenerating `tests/fixtures/r3_depth_inventory.json` in the live order with each row's classification. The stale cap-reader reason was corrected (an unreadable record counts as capped).
- Mutants: all 8 killed; M0 baseline (scratch, basetemp inside `mut/.tmp`) gave 278 passed. M3's first kills were spurious (basetemp outside the scratch root). It was rerun after the fix and killed by `[failed]`/`[timed_out]`.
- Then done: depth delta rerun, all mutants rerun, result section filled, Handoff, scratch cleanup.

### Attempt 2 result

| Finding | Fix | Tests |
|---|---|---|
| F1 (P2, class: a pooled percentile diluted by fast outcomes) | `target_verdict` = conjunction of `normal_path` (R-249: passed + timed-out as +inf; no pass = `undetermined`) and `all_jobs`; `not_met` only when no timed-out latency could meet it; per-population latency and `small_n`. Sibling forms probed: p50, censored members, an all-failed group, an unmeasured job | `test_fast_failures_never_lower_the_normal_path_percentile`, brute-force censoring oracle property, verdict tables (`test_method_comparison.py`) |
| F2 (P3) | README verdict list: `met`, `not_met`, `undetermined`, `not_comparable` and both populations | docs |
| F3 (P3, class: judge calls outside every stage) | root fix in `auto_reference_execution.finalize_auto_reference_result`: one summed `identity_verify` stage per finalization (multipass and single-pass Gemini/OpenAI routes); nothing recorded on a non-finite reading; first non-completed outcome | `test_auto_reference_execution.py`, `test_stage_timings.py` |
| F4 (residual, edit flow) | `r3-e2e-edit-plan/1` in `run_generation_e2e.py` plus the in-process adapter `edit_e2e_service.py`; `method_comparison` reads both flows (`prompt_set.flow`; the edit digest binds source SHA-256, provider profile and policy, never the source path) | `test_r3_e2e_edit_driver.py` (A run `completed_unverified`, B run `completed` on the same prompt, decided by the real `relative_attested`; report verdicts B `met`, A `undetermined`), `test_edit_e2e_service.py`, edit-flow tests in `test_method_comparison.py` |
| Item 5 | Confirmed truthful, gate unchanged: B attests only under `count_verified` (`candidate_coordinator.py:1493`); no committed profile sets it (only commented line `configs/services/correction.example.yaml:436`); `configs/README.md:73-74` and the note agree | code/config inspection |

Self-review fixes in this attempt: the driver writes `deliverable.<ext>` only for a stored pass (a stale digest with `passed: false` no longer names one); mypy `Literal` widening at `auto_reference_execution.py:255`; the JSON-depth inventory fixture (new adapter row, renamed moved functions, corrected cap-reader reason).

Configuration impact: the edit plan adds per-run values, all plan-file fields with no source default: `provider_profile_id`, the full `policy`, per-case `source_image` and `source_sha256`. Deadlines, cooldown and poll interval are shared with the generation plan. Source byte and pixel bounds come from the profile (`correction.service.max_image_bytes`/`max_image_pixels`). No profile key changed, so no golden re-pin.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Edit provider | plan `provider_profile_id` | `RegistryId` | `r3-e2e-edit-plan.example.json` (`flux2-klein-images-edit`) | `test_r3_e2e_edit_driver.py` (`local-sdxl-inpaint` round trip; refusal codes) | configurable |
| Edit policy | plan `policy` (every non-invariant `CorrectionPolicy` field, closed) | `CorrectionPolicy` | example (defaults) | non-default round trip; 25 parametrized refusals | configurable; `allow_cloud: true` refused (safety-bound: no paid-edit budget guard) |
| Source image | plan case `source_image`, `source_sha256` | `data/` or `runs/` containment, digest at plan read and again before submit | example (zero digests, must be replaced) | `read_plan` refusals; `source_digest_mismatch` at submit | configurable |
| Source bounds | `correction.service.max_image_bytes`/`max_image_pixels` (existing) | positive int | profiles | `test_from_resolved_needs_an_enabled_correction_service` (7/9), `test_the_source_bounds_must_be_positive_integers` | configurable |
| Edit profile | `--config` | correction service enabled, generation pipeline off, review automatic, in process | `r3-gen-8gb-correction.example.yaml` | 5 profile refusals in `test_r3_e2e_edit_driver.py` | configurable |
| Cancel retries | none | etag conflict only, 3 attempts, bounded by cancel grace | n/a | `test_cancel_gives_up_after_its_bounded_attempts_and_reports_the_row` | protocol-bound |
| Report verdict | spec target/percentile (existing) | existing | spec example | verdict tests | configurable |

Retained literals (attempt 2 changed path): `r3-e2e-edit-plan/1`, `identity_verify`, status and refusal codes, `_RESULT_KINDS`, `_CANCEL_ATTEMPTS = 3`, `MAX_SOURCE_BYTES` (envelope bound), `MAX_SOURCE_PATH_CHARACTERS`, `ACTOR_ID`, `call_record: cloud_not_allowed`: protocol-bound. `allow_cloud` false for edit plans, a deliverable only for a stored pass: safety-bound. Example zero digests: configurable (placeholder the plan refuses). Doubles (`MethodEditService`, `FakeStore`, `FakeDispatcher`, `FakeRuntime`, `Lifespan`, `FakeClock`): test-only. Defects: none open.

Checks (final bytes, once each; command pattern as attempt 1):
- `ruff check src tests scripts`: "All checks passed!"; `ruff format --check src tests scripts`: "855 files already formatted"; `flake8 src tests`: rc 0.
- `mypy --platform win32|linux src/image_correction` plus both scripts: first run 1 error (`auto_reference_execution.py:259`, `str` vs `Literal`); fixed; rerun "Success: no issues found in 283 source files" on both platforms.
- Focused pytest `-n 2`, 52 modules: the touched modules and the new edit tests; golden (`test_auto_reference_off_golden`), `test_evidence_hash_scopes`, `test_json_depth` and `test_r3_depth_attempt2/3`; every `test_*config*`; `test_r1_local_routes`; every `test_count_*` plus `test_relative_count_method`, `test_fix282_count_reading`, `test_generation_count_reseed` and `test_audit_plan_count`; every `test_edit_batching*`; the multipass tests (`test_reference_multipass`, `_a2`); the Gemini and OpenAI route tests (`test_gemini_correction_route`, `test_openai_images_correction_route`, `test_openai_images_route_fields`); the generation correction and pipeline tests; and both driver tests (`test_r3_e2e_generation_driver`, `_http`).
  - Result: 1 failed, 4091 passed. The failure is `test_closed_capability_inventory`: the depth fixture lacked the new adapter row and still named the two moved `generation_correction` functions. Fixed in `tests/fixtures/r3_depth_inventory.json` (regenerated in live order, each row classified).
  - Delta rerun (`test_json_depth`, `test_r3_depth_attempt2/3`): 208 passed.
- Development runs before the final bytes (new edit tests): 1 failed (the deliverable gate above, fixed), then 233 passed.

Mutants (scratch copy of `src tests prompts configs contracts scripts tasks`, basetemp inside the copy, focused tests, `-x -n 2`). The unmutated baseline over all mutant modules gave 278 passed. A first pass with basetemp outside the copy produced spurious M3 kills (path containment); every mutant was rerun with the fixed setup:

| ID | Mutation | Killed by |
|---|---|---|
| A2-M1 | normal path without timed-out censoring | `test_a_timed_out_job_is_a_lower_bound_never_a_survivor` |
| A2-M2 | `not_met` only when both populations miss | `test_fast_failures_never_lower_the_normal_path_percentile` |
| A2-M3 | `identity_verify` outcome always `completed` | `test_finalize_times_the_identity_judge_calls_as_one_stage[failed, timed_out]` |
| A2-M4 | adapter pass ignores caps | `test_an_automatic_reference_cap_is_never_a_pass` |
| A2-M5 | ambiguity check treats a review pause as running | `test_a_refusal_that_left_a_settled_job_is_still_a_refusal[awaiting_candidate_review]` |
| A2-M6 | deliverable written without a pass | `test_a_completed_job_without_a_verified_deliverable_is_never_a_pass[_no_pass-None]` |
| A2-M7 | no source digest re-check before submit | `test_a_source_changed_after_the_plan_is_never_submitted` |
| A2-M8 | edit prompt set without the source digest | `test_edit_runs_differing_in_a_bound_field_are_unequal[...]` |

not_run: the live edit and generation GPU runs (brief: the GPU round runs them); the full suite (worktree rule); mypy on `tests/` (not in the attempt-1 command either); Windows/Ubuntu CI (PM).

Stale evidence: the attempt-2 hash-scoped changes (`auto_reference_execution.py`, `correction_pipeline.py`) are in the same four manifests attempt 1 already made stale (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`). `generation_correction.py`, `method_comparison.py` and `edit_e2e_service.py` are in none, and `test_evidence_hash_scopes.py` passes. Profile digests are unchanged in this attempt.

PM decision pending user review: no pre-registered edit prompt set exists. The example's two relative-count prompts are illustrative, and its zero digests make it unrunnable until the user registers sources. The runbook has no edit arm yet (PM file); an edit run needs A and B variant profiles of `r3-gen-8gb-correction.example.yaml`.

## Handoff

- **Current status:** attempt 2 complete (F1-F4 and item 5); awaiting delta review. PM decisions pending user review: B active only with `count_verified` (no committed profile); no tracked variant profiles; no pre-registered edit prompt set (the example is illustrative, with zero digests).
- **What was already done:** attempt 1 (method B/A, SAM source count, timings, labels, report). Attempt 2: two-population verdict with `undetermined`; the `identity_verify` stage; the edit-flow driver, adapter and example plan; both flows in the report; the deliverable-only-for-a-pass gate; the depth fixture rows. Also tests, 8 mutants, lint/type and docs (r3_e2e README, note and index, implementation notes).
- **What the next agent must do:** review the attempt-2 delta (high-risk: false-pass gate, evidence binding, in-process lifecycle). PM: commit, CI, record the stale evidence (unchanged set) and add an edit arm to the GPU runbook. Then ask the user to pre-register the edit prompt set and sources and to decide on `count_verified` qualification. The live edit run is `not_run` (GPU round).
- **What must not be repeated:** the attempt-1 runs; the attempt-2 focused run (52 modules, 4091 passed plus the depth delta, 208 passed); mutants A2-M1..M8; lint/type on these bytes. Do not edit `audit_plan.count_removal_names` or `observation_audit` removal clustering (R3-COUNT-SAME-TARGET).

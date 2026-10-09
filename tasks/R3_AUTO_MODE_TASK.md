# R3-AUTO-MODE a1 task, research, gate inventory and configuration audit

Requirements: R-070, R-071, R-072, R-074, R-075, R-077, R-160, R-163, R-028, R-186 ([tasks/REQUIREMENTS.md](REQUIREMENTS.md)). Decisions: 148, 153b, 180a, 190a, 191d, 192, 194c, 195, 196, 199d, 202a, 202d, 210d, 214.

**Decision 214 (user, 2026-10-09):** approved PM decisions D-A1 (the runtime mints the bounded per-job route authorization itself, binding rule 2) and D-A2 (a gate that fires before any candidate exists ends in terminal non-success `FAILED` with a gate-specific reason, rule 3). They are user decisions, no longer pending. Q1-Q6 below remain pending.

## Task brief

- **Task name:** R3-AUTO-MODE a1 (fully automatic correction mode; high-risk: authorization, evidence binding, job state machine).
- **Responsible role:** Developer (delegated implementer).
- **Task difficulty and assigned model:** high; Claude Code, Sonnet 5.5, agent `sonnet-implementer-high`.
- **Reasoning effort and reason:** agent default; high-risk state machine plus authorization minting.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Objective:** with `correction.review.mode: automatic` no job stops in or ends in a state that needs a human; every former human exit maps to exactly one of (a) proceed, (b) `completed_unverified` with the best retained candidate, (c) terminal non-success with a precise reason, (d) unchanged hard refusal. `always_review` and `policy_selectable` stay byte-for-byte unchanged.
- **Current status:** implementation complete in the worktree `.tmp/worktrees/r3-auto-mode` (uncommitted); see Completion report.
- **What was already done:** see Handoff.
- **Scope and affected files:** `src/image_correction/automatic_review.py` (new), `candidate_coordinator.py`, `correction_runtime.py`, `correction_jobs.py`, `correction_jobs_api.py`, `correction_review_operator.py`, `correction_production.py`, `config.py`; profiles `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/services/correction.example.yaml`, `configs/r1-gemini-planner-e2e.example.yaml`, `configs/r1-white-mug-e2e.example.yaml`; tests; `docs/note/N075-automatic-mode-gate-map.md`.
- **Expected output / acceptance:** rules 1-7 of the brief, gate inventory below, tracked tests A1-A9 and SD tests, Hypothesis state-machine property test, 3-10 mutants, affected tests only.
- **Constraints:** project `.venv`; no git writes; no GPU, network, model, secrets; PM-owned files untouched.
- **What must not be repeated:** do not mint relation, plural, placement-decision, final-count or protected-evidence attestations; do not rerun a candidate after an ambiguous outcome; do not rewrite `runs/` evidence.

### Research required before code

Decisions 148, 153b, 180a, 190a, 191d, 192, 194c, 195, 196, 199d, 202a, 202d, 210d; N075 and its review; the R3-SEMANTIC-DEFAULT structural gate; `authorize_registered_candidates` and authorization validation. Answers are in `Research evidence`.

### Configuration impact

| Setting | Schema (source) | Profiles | Reason |
|---|---|---|---|
| `correction.review.mode` | `CorrectionReviewSettings.mode` (`config.py`), already required; guard `config.py:6377-6380` refuses non-production routes | `automatic` in dev, linux-h200, services/correction.example, r1-gemini-planner-e2e, r1-white-mug-e2e. Unchanged (guard or noncomposable): external-vllm-omni-flux2-klein (+9b), r1-c06-three-route-evaluation, r1-private-flux-evaluation, external-sglang-qwen-image-2-1 | R-071/R-160 |
| `correction.review.automatic_protected_evidence` (new) | `Literal["refuse","deployment_attests_no_masks"] \| None`; required explicit when mode is automatic, forbidden otherwise | `refuse` in every automatic profile | Rule 2: the runtime never mints a protected-evidence attestation. Open question Q1 |
| `correction.review.automatic_global_pass` (new) | `Literal["completed_unverified_only","structure_verified"] \| None`; same required/forbidden rule | `completed_unverified_only` | Rule 5: no calibrated structural metric set exists, so a global edit never auto-passes until a deployment declares `structure_verified`. Open question Q4 |
| Authorization lifetime | None new: expiry stays the destination-rights expiry (validated record equality, `reviewed_authorizations.py:1217`); the job deadline caps dispatch (`candidate_coordinator.py:444`) | none | Brief: derive from existing settings |
| Route scope | None new: `correction.candidate_policy.ordered_service_ids[:execution.max_edit_rounds]` | none | Rule 2 |
| Model, device, VRAM, workers, geometry, steps, seed, retries, paths, lifecycle | Unchanged. The mint runs SAM only through the existing `correction.support_preview` and segmentation settings and `service.support_timeout_seconds` | none | No new resource |

New config keys use `exclude_if` None so non-automatic profiles keep their `runtime_config_sha256` bytes (digest pins for the four unchanged profiles stay).

## Completion report

### Behaviour implemented

- `correction.review.mode: automatic` (R-070) freezes the per-job `candidate_review_mode`. The store refuses `NEEDS_REVIEW`, `AWAITING_ROUTE_AUTHORIZATION` and `AWAITING_CANDIDATE_REVIEW` for such a job and adds direct edges to `COMPLETED_UNVERIFIED` and `FAILED`. Legacy rows (mode `None`), `always_review` and `policy_selectable` keep every human state (regression tests).
- `AUTOMATIC_GATES` (G01-G36) is the allowlist: every former human exit names its gate and ends in one of proceed / `completed_unverified` with the ranked best candidate / terminal `FAILED` with a gate reason / unchanged hard refusal. An unknown gate or a `PROCEED` gate cannot settle a job.
- The runtime mints the per-job authorization itself (`register_automatic_plan`, decision 214 D-A1): same `register_human_reviewed_plan` record and store path, actor `automatic-mode`, only the ordered production-eligible routes within `max_edit_rounds`, expiry capped by the destination expiry and the job deadline, bound to job, plan, source and config hashes, idempotent. It refuses placement, plural (selection ALL), unattested protected evidence, SAM results other than exactly one candidate, relation envelopes and global approval the registry refuses. No relation, plural, placement-decision, final-count or protected-evidence attestation is ever minted.
- Pre-candidate refusals end `FAILED` with a gate-specific reason (decision 214 D-A2); hard refusals (permission, capability, rights, composite pixel integrity) never return a candidate.
- Candidate gates in the coordinator: ranking (technical failures excluded; most satisfied mandatory checks by count then fraction; smallest outside-support drift; earliest ordinal), violated or preservation-failed candidates only as `completed_unverified` with those reasons, an ambiguous outcome is never re-dispatched, an ADD candidate ends unverified (R-163), a global edit passes only with durable structure evidence, a passing verifier and `automatic_global_pass: structure_verified` (R-028/R-186, rule 5).
- Records: `AUTOMATIC_DISPOSITION` artifact (gate, outcome, `passed_automated_checks`, ranking inputs, excluded candidates, defect reasons; R-075) and the verifier relation of the delivered candidate (R-077, decision 196).
- Restart: `recover()` settles resting automatic jobs (plan and route authorization proceed; a legacy candidate pause becomes unverified) and ambiguous work (default `FAILED`, `completed_unverified` through the ranking settler).
- Operator preview gained `report_path=False` so the mint does not need the operator-file path; the human path keeps `report_path=True` and the same output.

### Files changed

Source: `automatic_review.py` (new), `candidate_coordinator.py`, `config.py`, `correction_jobs.py`, `correction_jobs_api.py`, `correction_production.py`, `correction_review_operator.py`, `correction_runtime.py`, and `automatic_review.py` added to the four evidence manifests `flux2_private_http.py`, `gemini_reference_smoke.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py`. Profiles: `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/services/correction.example.yaml`, `configs/r1-gemini-planner-e2e.example.yaml`, `configs/r1-white-mug-e2e.example.yaml`. Tests: five new `tests/unit/test_automatic_*.py`; edited `test_auto_reference_off_golden.py`, `test_wp8_evaluation.py`, `test_config.py`. Docs: this file, `docs/note/N075-automatic-mode-gate-map.md`, `docs/note/README.md` row N075. Repository docs (README, implementation notes, lessons) are left for the accepted attempt.

### Checks

| Check | Result |
|---|---|
| `ruff check` (20 changed Python files) | `All checks passed!` |
| `ruff format --check` | `20 files already formatted` |
| `mypy` (project config, 12 changed `src` files) | `Success: no issues found in 12 source files` |
| Affected tests (slot limiter, `-n 2`, 25 modules, run 2) | 1681 passed, 1 skipped, 8 failed. 7 of the 8 fail identically at the base `HEAD` (checked from a `git archive` copy): `test_private_flux_evaluation.py` x2 (dev.yaml orders qwen first), `test_support_preview_attempt2_operator.py` `*-global` x3 (AuditPlan global validation), `test_auto_reference_a8_storage.py` x2 (store schema is 9, tests expect 8). The 8th, `test_config.py::test_correction_profile_consumes_non_default_service_and_store_overrides`, was mine (the `always_review` override kept the automatic keys); fixed, rerun green |
| After fixes: `test_automatic_coordinator.py` + `test_config.py` | 212 passed; the 4 coordinator tests added afterwards pass (relation G16, empty mask G24, composite G15/G21 x2) |
| Hypothesis | `test_property_no_automatic_run_needs_a_human_or_carries_a_false_pass`, `test_property_only_authorized_routes_are_ever_dispatched`, `test_property_authorization_scope_never_exceeds_the_configured_routes` (ci profile, 40 examples) |

### Targeted mutants (copied source tree, focused tests, `-o pythonpath=<copy>`)

All 10 KILLED. First attempt had pytest `pythonpath = ["src"]` shadowing the copy (all survived); the runner now overrides it.

| ID | Mutation | Killed by |
|---|---|---|
| M1 | tie-break `-ordinal` | `test_ranking_order_is_count_then_fraction_then_drift_then_ordinal[earliest_ordinal...]` |
| M2 | satisfied count removed from rank 1 | same test `[more_satisfied_wins]` |
| M3 | G09 made `PROCEED` | `test_allowlist_is_total_and_only_the_three_continuations_proceed` |
| M4 | technical failures no longer excluded | `test_ranking_excludes_technical_failures_...` |
| M5 | settlement not idempotent for ended job | `test_settlement_is_idempotent_for_a_job_that_already_ended` |
| M6 | unverified settlement records a pass | `test_unverified_settlement_returns_best_candidate_...` |
| M7 | G20 qualification check inverted | `test_global_edit_passes_only_with_bound_structure_and_a_qualified_check` |
| M8 | route bound ignores `max_edit_rounds` | `test_the_route_bound_never_exceeds_the_configured_order_or_round_budget` |
| M9 | config accepts partially declared automatic keys | `test_invalid_or_missing_automatic_keys_are_refused` |
| M10 | hard refusals rank a candidate | `test_hard_refusals_never_return_a_candidate[G15]` |

### Digest, golden and evidence hash scopes that change

| Scope | Change | Handling |
|---|---|---|
| Runtime config digest of `configs/dev.yaml`, `linux-h200.yaml`, `services/correction.example.yaml`, `r1-gemini-planner-e2e.example.yaml`, `r1-white-mug-e2e.example.yaml` | new (review block gains mode and two keys) | five pins updated in `test_auto_reference_off_golden.py` (old to new in the diff). The four other pinned profiles keep their digests (keys use `exclude_if` None). `tasks/reports/r3-stage-*` keep the historical digests untouched |
| Implementation manifests (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence` micro-batch and capacity-one, `qwen21_qualification` HTTP) | gain `automatic_review.py`; seven hashed modules changed bytes (`candidate_coordinator`, `config`, `correction_jobs`, `correction_jobs_api`, `correction_production`, `correction_review_operator`, `correction_runtime`) | `test_evidence_hash_scopes.py` closure equality passes. Every existing HTTP, served, capacity-one and Gemini-reference evidence report becomes stale by design and must be requalified by its owner; no `runs/` evidence was rewritten |
| Evaluation profile digests (`r1-c06...`, `r1-private-flux...`, external vllm-omni) | unchanged | n/a |

### `not_run` and gaps

- Full suite: `not_run` by rule (Ubuntu CI is canonical). Windows and Linux CI: `not_run`.
- Live inference, H200, 60-prompt R3-E2E false-pass measurement: `not_run`; no false-pass claim is made.
- Gate branches without a dedicated tracked test (see the inventory Test column): G04 in-process planning-ambiguity transition, G10 cursor-past-routes, G18 non-pass branch, G21 durable-verify branch, G33 global proceed at the mint, A6 automatic-specific expired lease (unchanged existing tests cover the refusal).
- `test_private_flux_evaluation.py`, `test_support_preview_attempt2_operator.py`, `test_auto_reference_a8_storage.py` failures above are pre-existing at the staging `HEAD`, reported to the PM, not fixed here.
- Premortem rows: A1 `test_placement_and_plural_plans_...`, `test_a_first_route_support_refusal_...`; A2 `test_violated_candidate_on_the_last_route_...`; A3 `test_verifier_relation_is_recorded_for_every_independence_scope`; A4 `test_unverified_settlement_returns_best_candidate_...` (violated mandatory counted, never a pass); A5 global parametrized test; A7 route-scope and retry-budget tests; A8 `test_automatic_mode_still_refuses_a_non_production_route`; A9 ambiguity tests with exact reason codes.

### Self-review (CLAUDE.md s13 single pass)

| Dimension | Result |
|---|---|
| Correctness / edge and failure paths | Allowlist total (36 gates), idempotent settlement, no re-dispatch after ambiguity, restart recovery. Disposition write failure is logged and cannot change state (residual R3) |
| Security / authorization | Mint reuses the validated human path; reserved actor id closed to the human path; no attestation minted; scope capped by routes, rounds and deadline |
| Evidence binding | Disposition and ranking read hash-bound reports; unverifiable reports excluded; five profile pins and four manifests updated and listed |
| Configuration audit | Rows above; no `defect` literals |
| Lifecycle / cleanup | No service, worker or GPU started; scratch removed |
| Tests / docs | Findings above; repository docs deferred to acceptance except N075 and its index row |

### Residuals

- R1: legacy `NEEDS_REVIEW` rows are left alone. R2: legacy `None`-mode jobs keep the old human behaviour. R3: a disposition write failure is logged only. R4: the mint runs SAM while the dispatcher lock is held during recovery. R5: `AWAITING_PLAN_REVIEW` remains a transient persisted state before the automatic mint (it is not a resting state).

### Research evidence

| Question | Source | Raw or summary | Finding | Class |
|---|---|---|---|---|
| What is decision 148? | `.tmp/pm-input/DECISIONS_INDEX-main.md` row 148; `candidate_coordinator.py:1049-1069`; `reviewed_authorizations.py:1263-1283` | summary + source | Introducing content (declared ADD, unobserved entity) executes only under the registry authority of an attested v2 F4 decision; a human attests SOURCE count and final count. No `approved_scope` placement call | source-verified |
| 153b global auto-pass | row 153; `result_gate.py:110-161`; `tasks/R3_SEMANTIC_DEFAULT_TASK.md` lines 191-257, 310, 478 | raw | Global edits may pass only when the VLM pairwise structural inventory is `UNCHANGED`; result gate is mode-free; "structural qualification" (false-pass calibration) was NOT done and is out of SD scope | source-verified |
| 180a | row 180 | summary | A3 ADD goes through proposal publication and F4 attestation under `review_required` | documented |
| 190a, 191d | rows 190, 191 | summary | Automatic mode is switched by validated config; fully automatic, false passes minimised | documented |
| 192 | row 192 | summary | Unconfirmable result returns the best candidate labelled unverified, never passed; never waits for a reviewer | documented |
| 194c | row 194 | summary | ADD without a qualified automatic count verifier returns `completed_unverified` | documented |
| 195 | row 195 | summary | Ranking and observed-rate target approved | documented |
| 196 | row 196; `verification_contracts.py:309-407` | source | Independence scope `trust_all` default, `model`, `provider`; relation (`same_model`, `same_provider_different_model`, `different_provider`) always recorded in `VerificationProvenance`; `is_trusted_verifier` derives from relation + scope | source-verified |
| 199d, 202a | rows 199, 202 | summary | Automatic ON in committed profiles; unverifiable returns best candidate as `completed_unverified` | documented |
| 202d | row 202 | summary | ADD cases end unverified; user verifies on an HTML page (separate task) | documented |
| 210d | row 210 | summary | Semantic F4 table for unproven global edits | documented |
| N075 and its review | `docs/note/N075-automatic-mode-gate-map.md`; `.tmp/pm-input/n075-review-gemini-20261009.md` | raw | Citations G01/G06/G08/G10 wrong; >20 omitted human exits; "never mint attestations" accepted | source-verified |
| Authorization contract | `correction_runtime.py:1212-1286`; `correction_jobs.py:2713`; `reviewed_authorizations.py:395-446,1204-1492`; `correction_review_operator.py:968-1205` | raw | One immutable authorization per job and route (`:414-423`); expiry equals destination expiry (`:1217`); `actor_id`, `request_sha256`, `config_sha256`, review bundle hash, support evidence and provenance `reviewed_by` are all re-bound on every load; `_require_selected_route` ties the registered route to `job.candidate_index` | source-verified |
| Why is `protected_evidence_complete` a gate? | `support_assembly.py:674-675`, `correction_review_operator.py:523-555` | source | `_preflight` refuses every plan until a human sets it; the operator file cannot carry masks, so it is a pure attestation | source-verified |
| Store transitions | `correction_jobs.py:425-498,1304-1394` | source | `COMPLETED_UNVERIFIED` is reachable only from `CANDIDATE_RUNNING`; placement children may end `COMPLETED_UNVERIFIED` only with the decision proof (`:1273`) | source-verified |
| WP8 mapping | `wp8_contracts.py:1460-1496`, `wp8_evaluation.py:877-880` | source | `completed_unverified` and `needs_review` both map to `Outcome.REVIEW`; WP8 profile validation refuses automatic mode, so the collapse is unreachable there | source-verified |

## Gate inventory (automatic-mode disposition)

Test names are `tests/unit/<file>::<test>`. Disposition letters: a proceed, b `completed_unverified` with the best retained candidate (else c), c `FAILED` with a precise reason, d unchanged hard refusal (`FAILED`, the refusal's own code).

| ID | Gate | File:line (pre-change) | Trigger | Automatic disposition | Reason code | Evidence recorded | Test |
|---|---|---|---|---|---|---|---|
| G01 | Planner stopped for review | `correction_runtime.py:1182-1188` | `PreEditorStatus.NEEDS_REVIEW` | c FAILED | `planning_requires_review` | planning evidence artifact (gate reason codes) | test_automatic_dispatch.py::test_planner_review_stop_fails_terminally |
| G02 | Placement proposal parent | `correction_runtime.py:1136-1141`, `correction_jobs.py:1132,2431,2461` | NEEDS_REVIEW + placement proposal (ADD) | c FAILED, publisher not called | `placement_attestation_unavailable_automatic` | planning evidence | test_automatic_dispatch.py::test_add_parent_fails_with_the_placement_reason |
| G03 | Plan review pause | `correction_runtime.py:1196-1210` | reviewable plan | a mint then `CANDIDATE_QUEUED` | `candidate_auto_authorized` | authorization records, `REVIEWED_PLAN` artifact with `authorized_by` | test_automatic_mint.py::test_mint_registers_a_bounded_automatic_authorization_idempotently; test_automatic_dispatch.py::test_automatic_job_plans_authorizes_and_completes_without_a_person |
| G04 | Planning ambiguity | `correction_runtime.py:1496-1505`, store `:2929-2936` | exception/timeout/restart while PLANNING | c FAILED, no retry | `planning_outcome_ambiguous`, `restart_after_ambiguous_work` | job event | test_automatic_mode.py::test_recovery_settles_ambiguous_automatic_work_without_a_human_state (restart form); the in-process `_transition_planning_ambiguous` branch is not separately exercised |
| G05 | Background failure | `correction_runtime.py:1462-1470` | task failure in PLANNING/CANDIDATE_RUNNING | b else c | `background_outcome_ambiguous` | disposition | test_automatic_dispatch.py::test_background_failure_settles_without_a_human_state |
| G06 | Cleanup failure on cancel | `correction_runtime.py:1442-1447` | interrupt cleanup raised | b else c | `cancellation_cleanup_failed` | disposition | test_automatic_dispatch.py::test_background_failure_settles_without_a_human_state (`record_interrupt_failure`) |
| G07 | Candidate run cancelled/raised | `correction_runtime.py:1309-1315,1333-1348` | exception in CANDIDATE_RUNNING | b else c, no re-dispatch | `candidate_outcome_ambiguous` | disposition | test_automatic_dispatch.py::test_ambiguous_editor_failure_is_never_redispatched |
| G08 | Restart after ambiguous work | `correction_jobs.py:2927-2936` | PLANNING/CANDIDATE_RUNNING at startup | c default, b through callback | `restart_after_ambiguous_work` | job event, disposition | test_automatic_mode.py::test_recovery_settles_ambiguous_automatic_work_without_a_human_state, test_recovery_hands_an_automatic_job_to_the_ranking_settler |
| G09 | Route authorization missing/expired | `candidate_coordinator.py:456-470` | no authorization for route | b else c | `candidate_route_authorization_required` | disposition | test_automatic_coordinator.py::test_missing_route_authorization_fails_instead_of_waiting |
| G10 | Routes exhausted at start | `candidate_coordinator.py:424-430` | cursor past routes | b else c | `candidate_routes_exhausted` | disposition + ranking | test_automatic_mode.py::test_allowlist_is_total_and_only_the_three_continuations_proceed (allowlist entry only; the cursor-past-routes branch is not separately exercised) |
| G11 | Capability probe raised | `candidate_coordinator.py:481-487` | `route.supports` raised | b else c | `candidate_support_probe_failed` | disposition | test_automatic_coordinator.py::test_probe_and_unsupported_gates_end_failed_with_their_codes |
| G12 | Last route unsupported | `candidate_coordinator.py:495-505` | unsupported skip on final route | b else c | `candidate_routes_exhausted` | skip record + disposition | test_automatic_coordinator.py::test_probe_and_unsupported_gates_end_failed_with_their_codes |
| G13 | Cleanup failed after attempt | `candidate_coordinator.py:650-656` | cleanup raised or too slow | b else c | `candidate_cleanup_failed` | disposition | test_automatic_coordinator.py::test_failed_cleanup_never_returns_the_candidate_as_a_pass |
| G14 | Outcome ambiguous | `candidate_coordinator.py:665-670` | execution error or no result | b else c, never retried | `candidate_outcome_ambiguous` | disposition | test_automatic_coordinator.py::test_ambiguous_run_is_never_retried_and_keeps_the_prior_candidate, test_ambiguous_run_without_a_candidate_fails_with_the_precise_reason (A9) |
| G15 | Composite evidence unbound (persist) | `candidate_coordinator.py:699-713` | persist failed for composite candidate | d FAILED (pixel integrity) | `composite_evidence_unbound` | disposition, no candidate returned | test_automatic_coordinator.py::test_composite_evidence_unbound_is_a_hard_refusal |
| G16 | Relation envelope candidate | `candidate_coordinator.py:719-726` | candidate used a relation envelope | b | `relation_candidate_review_required` | disposition | test_automatic_coordinator.py::test_relation_candidate_is_delivered_unverified_never_passed |
| G17 | Final count required (ADD child) | `candidate_coordinator.py:727-733` | `_requires_final_count` | b | `placement_final_count_required` | disposition | test_automatic_coordinator.py::test_add_plan_candidate_ends_unverified_never_passed (R-163) |
| G18 | Global structure non-pass | `candidate_coordinator.py:734-779` | global edit, status NEEDS_REVIEW | b (non-pass: first non-pass reason) | `global_structure_authorization_unbound` or gate reason | disposition | test_automatic_coordinator.py::test_global_edit_passes_only_with_bound_structure_and_a_qualified_check (non-pass branch is not separately exercised) |
| G19 | Global structure evidence unbound | `candidate_coordinator.py:780-792` | PASSED but no durable global evidence | b | `global_structure_evidence_unbound` | disposition | test_automatic_coordinator.py::test_global_edit_passes_only_with_bound_structure_and_a_qualified_check |
| G20 | Global pass qualification (rule 5) | `candidate_coordinator.py:814-832` (new check) | global PASSED while `automatic_global_pass` is `completed_unverified_only` | b | `global_structure_check_unqualified` | disposition | test_automatic_coordinator.py::test_global_edit_passes_only_with_bound_structure_and_a_qualified_check (A5) |
| G21 | Composite evidence unbound (verify) | `candidate_coordinator.py:793-813` | composite integrity not provable | d FAILED | `composite_evidence_unbound` | disposition | test_automatic_coordinator.py::test_composite_evidence_unbound_is_a_hard_refusal (durable-verify branch is not separately exercised; `test_candidate_coordinator.py` covers the legacy-mode form) |
| G22 | Candidate review pause | `candidate_coordinator.py:814-832` | reviewable but not PASSED, or ineligible route | NOT_COMPLETED: next route while routes remain; else b. Other statuses b | `candidate_review_required`, `candidate_rejected_by_gate`, `candidate_routes_exhausted` | disposition + ranking | test_automatic_coordinator.py::test_rejected_candidates_advance_automatically_and_the_best_is_returned, test_violated_candidate_on_the_last_route_is_returned_unverified (A2), test_technical_rejection_advances_then_a_later_route_may_pass |
| G23 | Not retry-safe | `candidate_coordinator.py:833-851` | FAILED/UNSUPPORTED not provably pre-call | CANCELLED stays; UNSUPPORTED: d with the refusal's code; no candidate: c with `result.reason_codes[0]`; else b | `candidate_outcome_not_retry_safe` or refusal code | disposition | test_automatic_coordinator.py::test_only_technical_failures_end_failed_without_a_candidate; test_automatic_mint.py::test_a_first_route_support_refusal_is_a_hard_refusal (A1) |
| G24 | Empty reviewed mask no-op | `candidate_coordinator.py:841-845` | verified composite no-op | c FAILED | `candidate_support_mask_empty` | disposition | test_automatic_coordinator.py::test_empty_mask_no_op_fails_closed_without_a_candidate |
| G25 | Routes exhausted after gate rejection | `candidate_coordinator.py:852-864` | last route rejected | b else c | `candidate_routes_exhausted` | disposition + ranking | test_automatic_mode.py::test_unverified_settlement_returns_best_candidate_with_defects_and_ranking_inputs, test_automatic_coordinator.py::test_violated_candidate_on_the_last_route_is_returned_unverified; test_automatic_coordinator.py::test_property_no_automatic_run_needs_a_human_or_carries_a_false_pass (A7) |
| G26 | Human candidate review API | `candidate_coordinator.py:874-979` | `review_candidate` | unchanged; unreachable (no `AWAITING_CANDIDATE_REVIEW` for an automatic job); legacy rows converted at recovery | n/a | n/a | test_automatic_dispatch.py::test_restart_settles_a_legacy_candidate_pause_of_an_automatic_job; test_automatic_coordinator.py::test_other_modes_still_pause_for_a_human (regression) |
| G27 | Legacy `AWAITING_*` of an automatic job | `correction_jobs_api.py:394-444` (`recover`) | startup finds resting automatic job | a (plan/route) or b (candidate review) | `candidate_auto_authorized`, `candidate_review_required` | disposition | test_automatic_dispatch.py::test_restart_recovers_an_automatic_job_resting_at_plan_review |
| G28 | Protected evidence attestation | `support_assembly.py:674-675` | `protected_evidence_complete` false | c FAILED when `refuse` | `automatic_protected_evidence_unattested` | none (nothing minted) | test_automatic_mint.py::test_protected_evidence_is_never_attested_unless_the_deployment_declares_it |
| G29 | Plural approval | `support_assembly.py:810-813,928-931` | EXISTING region with selection ALL | c FAILED | `automatic_plural_approval_unavailable` | none | test_automatic_mint.py::test_placement_and_plural_plans_are_refused_before_any_sam_spend |
| G30 | SAM candidate selection | `support_assembly.py:805-809,893-898` | ONE/ROI region: not exactly one trusted detected candidate | c FAILED | `automatic_sam_no_candidates`, `automatic_sam_selection_ambiguous`, `automatic_sam_review_required` | frozen preview artifact | test_automatic_mint.py::test_sam_selection_is_automatic_only_for_exactly_one_candidate, test_sam_failure_is_a_terminal_refusal_not_a_review |
| G31 | Placement authority | `support_assembly.py:711-757`, `reviewed_authorizations.py:1263-1283` | PLACEMENT region or introduced content | c FAILED (forbidden content: d `placement_not_permitted`) | `automatic_placement_attestation_unavailable` | none | test_automatic_mint.py::test_placement_and_plural_plans_are_refused_before_any_sam_spend (A1) |
| G32 | Relation envelope approval | `support_assembly.py:1081-1130` | relation edit without v4 approval | status from `_preflight`: NEEDS_REVIEW -> c `automatic_<reason>`; UNSUPPORTED -> d reason | mapped | none | test_automatic_mint.py::test_support_refusals_map_to_exactly_one_allowlist_gate; test_automatic_dispatch.py::test_pre_candidate_refusal_ends_failed_with_its_gate_reason |
| G33 | Global evidence | `support_assembly.py:713-725` | GLOBAL region | a: `AutomaticGlobalRegionApproval` ids copied; permission refusal stays d | `global_edit_not_permitted` | authorization evidence | not separately exercised: the global recipe approval proceeds through the registry and is covered only by the unchanged registry tests (listed under not_run) |
| G34 | Permission/capability/rights refusals | `support_assembly.py:679,699,710,723,736,743,748,759,765`, `correction_runtime.py:load_request_assets` | UNSUPPORTED support status | d FAILED with the refusal code | unchanged codes | none | test_automatic_mint.py::test_a_first_route_support_refusal_is_a_hard_refusal, test_support_refusals_map_to_exactly_one_allowlist_gate (A5, A6 permission forms) |
| G35 | Automatic authorizer unavailable | `correction_runtime.py` (`authorize_automatically`) | automatic job but no authorizer wired | c FAILED | `automatic_authorizer_unavailable` | none | test_automatic_dispatch.py::test_automatic_job_without_an_authorizer_fails_before_any_candidate |
| G36 | Mint could not complete | `correction_review_operator.py` (`register_automatic_plan`) | any mint exception or refusal not mapped above | c FAILED | `automatic_authorization_refused` | none | test_automatic_dispatch.py::test_unexpected_authorizer_error_is_terminal_and_logs_only_the_class |
| H01 | Non-production route (outside the allowlist: configuration) | `config.py:6377-6380` | automatic + non-production route | configuration error (unchanged) | n/a | n/a | `test_automatic_mode_still_refuses_a_non_production_route` (A8) |
| H02 | Auto-reference purge (outside the allowlist: unchanged) | `correction_jobs.py:1329-1335` | purge marked | FAILED (unchanged) | `auto_reference_authority_revoked` | n/a | existing tests |
| H03 | Cancellation, deadline (outside the allowlist: unchanged) | `candidate_coordinator.py:436-450` | cancel or deadline wins | unchanged CANCELLED/TIMED_OUT | existing | n/a | `test_cancellation_and_deadline_keep_their_terminal_states` |
| H04 | WP8 outcome map (outside the allowlist: unchanged) | `wp8_contracts.py:1464` | `completed_unverified` | unchanged map, documented; `state` and `reason_code` stay distinct in the receipt | n/a | n/a | `test_wp8_outcome_review_collapse_documented` |

## Open questions and PM decisions pending user review (never guessed)

- **Q1 (D-A3) protected evidence.** Rule 2 forbids minting a protected-evidence attestation, yet `_preflight` refuses every plan until `protected_evidence_complete` is true and no machine evidence supplies it (the operator can only attest it with an empty mask list). Taken literally every automatic job ends at the mint with `automatic_protected_evidence_unattested`. Conservative implemented choice: committed profiles declare `automatic_protected_evidence: refuse`. To make automatic mode run, the user must approve flipping a profile to `deployment_attests_no_masks` (a deployment-owner declaration equal to what a reviewer attests today). Until then the committed automatic profiles fail closed at planning end.
- **Q2 ADD vs decision 148 / R-163.** An ADD (or any introduced content) needs an attested F4 placement decision, never minted; the F4 substrate also requires a `NEEDS_REVIEW` parent. Implemented: ADD parent ends `FAILED` `placement_attestation_unavailable_automatic`; a human-attested placement child (future HTML page) ends `completed_unverified` at the final-count gate (G17). R-163 "ADD ends completed_unverified" is therefore reachable only through that child.
- **Q3 SAM selection.** Automatic proceed only when SAM reports `detected` with exactly one candidate per ONE/ROI region; every other result is a pre-candidate terminal (rule 3). Selection ALL is refused (plural approval is an attestation).
- **Q4 qualified metric set (rule 5).** R3-SEMANTIC-DEFAULT implemented a VLM pairwise inventory/identity/layout check, not a calibrated metric set, and left qualification out of scope. `automatic_global_pass: completed_unverified_only` makes every automatic global result `completed_unverified`; `structure_verified` is the declaration a calibrated deployment would use.
- **Q5 WP8 collapse.** `completed_unverified` and `needs_review` both map to `Outcome.REVIEW`; WP8 refuses automatic profiles, so no versioned change was made. A future WP8 consumer of automatic runs must add a distinct outcome under a new contract version.
- **Q6 retry policy.** Automatic mode moves to the next configured route only after a `NOT_COMPLETED` candidate (the mode's equivalent of a reviewer reject); `NEEDS_REVIEW` and other unverifiable statuses exit immediately with the best candidate to avoid spend.

## Configuration audit

Test files: `C` = `tests/unit/test_automatic_config.py`, `M` = `test_automatic_mint.py`, `K` = `test_automatic_coordinator.py`, `A` = `test_automatic_mode.py`, `D` = `test_automatic_dispatch.py`.

| Changed value | Config path / source | Validation | Example / profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Review mode default `automatic` | `correction.review.mode` (`config.py` `CorrectionReviewSettings`) | `Literal`; guard refuses non-production routes (`config.py:6377-6380`) | `automatic` in 5 profiles (see Configuration impact) | override to `always_review` and `policy_selectable`: `C::test_overriding_the_default_to_a_human_mode_is_possible_per_profile`; invalid: `C::test_automatic_mode_still_refuses_a_non_production_route` | configurable |
| Protected-evidence declaration | `correction.review.automatic_protected_evidence` | `Literal["refuse","deployment_attests_no_masks"]`; required when mode is automatic, forbidden otherwise; unknown values and `True` refused | `refuse` in 5 profiles | both values: `C::test_every_valid_value_loads_and_reaches_the_coordinator_settings`, `M::test_protected_evidence_is_never_attested_unless_the_deployment_declares_it`; missing/invalid: `C::test_invalid_or_missing_automatic_keys_are_refused`, `C::test_automatic_keys_are_refused_outside_automatic_mode` | configurable |
| Global auto-pass policy | `correction.review.automatic_global_pass` | `Literal["completed_unverified_only","structure_verified"]`; same required/forbidden rule; coordinator re-validates | `completed_unverified_only` in 5 profiles | both values reach `CandidateSettings`: `C::test_every_valid_value_loads_and_reaches_the_coordinator_settings`; behaviour: `K::test_global_edit_passes_only_with_bound_structure_and_a_qualified_check`; invalid: `K::test_invalid_global_pass_setting_is_refused` | configurable |
| Digest stability of unchanged profiles | both keys use `exclude_if` None | n/a | four non-automatic profiles keep `runtime_config_sha256` | `tests/unit/test_auto_reference_off_golden.py` (five automatic-profile pins updated, four unchanged pins untouched) | n/a |
| Authorization route scope | derived: `candidate_policy.ordered_service_ids[:execution.max_edit_rounds]` (`automatic_route_bound`) | prefix of the configured order, never longer | none (derived) | `M::test_the_route_bound_never_exceeds_the_configured_order_or_round_budget`, `M::test_property_authorization_scope_never_exceeds_the_configured_routes` | configurable (existing settings) |
| Authorization lifetime | derived: destination-rights expiry (validated record equality), job deadline caps dispatch | existing `reviewed_authorizations` validation | none | `M::test_mint_registers_a_bounded_automatic_authorization_idempotently`, `K::test_cancellation_and_deadline_keep_their_terminal_states` | configurable (existing settings) |
| SAM time at the mint | existing `service.support_timeout_seconds`, `correction.support_preview` | existing | existing | `M::test_sam_failure_is_a_terminal_refusal_not_a_review` | configurable (existing) |
| Reserved reviewer identity `automatic-mode` (`AUTOMATIC_REVIEWER_ID`) | constant | the human operator path refuses it | n/a | `M::test_the_automatic_reviewer_identity_is_closed_to_the_human_path` | protocol-bound |
| Schema names `correction-automatic-disposition-v1`, `correction-automatic-authorization-v1`, media type | constants | canonical JSON, schema checked by tests | n/a | `A::test_unverified_settlement_returns_best_candidate_with_defects_and_ranking_inputs` | protocol-bound |
| Gate ids G01-G36 and `AUTOMATIC_*` reason codes | `AUTOMATIC_GATES` | total allowlist; unknown gate raises | n/a | `A::test_allowlist_is_total_and_only_the_three_continuations_proceed`, `A::test_refusal_and_settlement_reject_continuation_and_unknown_gates` | protocol-bound |
| Reason-code grammar and fallback `candidate_outcome_not_retry_safe` | `_REASON`, `_FALLBACK_REASON` | store grammar | n/a | `A::test_an_unstorable_reason_code_falls_back_to_a_safe_one` | protocol-bound |
| Report size cap 8 MiB (`_MAX_REPORT_BYTES`) | constant | oversized report excluded, not ranked | n/a | `A::test_an_oversized_report_is_excluded_not_ranked` | safety-bound (bounded parser) |
| Ranking order (count, fraction, drift, ordinal) | `CandidateRanking.sort_key` | decision 195, PM rule 4 | n/a | `A::test_ranking_order_is_count_then_fraction_then_drift_then_ordinal` | safety-bound (false-pass minimisation, not a deployment choice) |
| `editor_seed=None` in the mint | `register_automatic_plan` | the authorization carries no seed; the route settings own the seed | n/a | `M::test_mint_registers_a_bounded_automatic_authorization_idempotently` | protocol-bound |
| Model, device, VRAM, workers, geometry, steps, guidance, retries, directories, lifecycle | unchanged | unchanged | unchanged | unchanged | n/a (no new value) |

No `defect` literals remain in the changed path. Residuals recorded in the Completion report.

## Handoff

- **Current status:** a1 implementation complete in the worktree, uncommitted; tests, mutants, lint and mypy as in the Completion report. Pending user decisions: Q1-Q6 (D-A1 and D-A2 are decision 214).
- **What was already done:** see Completion report; N075 corrected; five profiles set to `automatic` with explicit keys; five new test modules, three edited.
- **What the next agent must do:** decide Q1 (without `deployment_attests_no_masks` every automatic job fails closed at the mint); requalify the evidence reports whose manifests changed; accepted attempt updates README, `docs/`, `implementation-notes.md`, `tasks/LESSONS_LEARNED.md`; reviewers add at most 3 mutants and probe the mint (high-risk, two reviewers).
- **What must not be repeated:** do not mint relation, plural, placement-decision, final-count or protected-evidence attestations; do not re-dispatch after an ambiguous outcome; do not rewrite `runs/` evidence; run mutants with `-o pythonpath=<copy>` because `pyproject.toml` pins `pythonpath = ["src"]`.

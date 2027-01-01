# N068 Blocking gates inventory

Date: 2026-10-08. Scope: documentation only; code on `main` at f5143d2 read, nothing run. Companion: [N067](N067-feature-configuration-matrix.md) (key paths are reused, rows cited as `N067 r<n>`).

Evidence class: every "Effect on quality target" cell is `reasoned` (code reading), not measured. Paths are under `src/image_correction/` unless stated. `PS` = `policy.*` request/deployment policy.

Control classes: `invariant` (safety reason named), `threshold` (key and default), `switch` (key and default), `policy` (depends on preservation_mode, allow_global_edit, placement_approval or review.mode).

Prompt classes: MO missing object, CT count, AT attribute, SP spatial relation, NG negation, TX text on object, EV event/action, GL global context (time, weather, season, style), RF reference concept.

## 1. Gates by stage

### 1.1 Startup and profile load (outcome: refused at load)

| # | Gate and codes | Trigger | Control | Effect on quality target | Evidence |
|---|---|---|---|---|---|
| S1 | Route eligibility: production route needs `live_endpoint` qualification, third party is evaluation only | unqualified Images Edit route in an ordered list | invariant (no unqualified route advertised) | none for edits; blocks a profile with an unqualified Qwen route | config.py:3118-3138 |
| S2 | Unknown or disabled route, missing technical settings, capacity-one Images Edit route refused (decision 56) | profile composition error | invariant | none | config.py:4904-5103 |
| S3 | candidate stage below support + `max_edit_rounds` x slowest chained editor + cleanup (decision 282c; was `max_edit_rounds < len(ordered routes)`), concurrency, planner required (artifact retention is unconditional; `save_artifacts` removed) | profile values | invariant | none | config.py:4904-5103 |
| S4 | Timeout nesting (planning, support >= SAM end-to-end, candidate >= support+editor+cleanup, job >= planning+n*candidate) | profile values | invariant | none | config.py:4904-5103 |
| S5 | ~~One preservation strategy per ordered policy (decision 114)~~ lifted by R-025 (decisions 156, 203a) | mixed native_only and composite routes | removed | none: each route is validated alone | config.py:4381-4407; DI 114 |
| S6 | Automatic review refused with a non-production route | `review.mode: automatic` plus evaluation route | invariant | none | config.py:5080-5083 |
| S7 | Cloud: Gemini route needs `allow_cloud`; third-party images need cloud policy; Gemini planner fallback rules | `allow_cloud` false (default) | policy (`policy.allow_cloud`, default false) | none locally; no cloud fallback by design | config.py:4888-4902, 4972, 5217-5224 |
| S8 | `reference_asset_paste` and `generated_region_reinsert` | any value but false | invariant (pixel integrity, CLAUDE.md s10) | none | `PolicySettings.refuse_pixel_integrity_bypass` and `contracts.CorrectionPolicy.refuse_pixel_integrity_bypass` (strict bool, true refused) |
| S9 | Placement settings ranges: `max_placements_per_audit` ge 1 le 8 (protocol bound `MAX_PLACEMENT_GROUPS`; above 1 only with enabled automatic ADD `vlm_reading`, decision 282b), `min_host_contact_fraction` ge 0.1 | out-of-range value | invariant (protocol bound) and threshold | caps MO/CT at the configured object kinds per audit (one for F4) | config.py `PlacementPlanningSettings` |
| S10 | Managed CUDA environment: ambient `CUDA_VISIBLE_DEVICES` remap refused; `resource_unavailable` | startup | invariant (GPU ownership) | none | resource_envelope.py; N067 r3.19 |
| S11 | Route authorization or evidence stale or unavailable at production start | stale qualification | invariant | none | correction_production.py:179, 556, 975-994, 1061-1071 |

### 1.2 Request admission (outcome: refused request)

| # | Gate and codes | Trigger | Control | Effect on quality target | Evidence |
|---|---|---|---|---|---|
| A1 | Request policy exceeds deployment policy (rounds, VLM calls, cloud/pose/layout/global, placement scope, same-size) | request asks more than deployment | policy (deployment `PS.allow_*`, all default false) | GL, EV, RF need allow flags: request and deployment must both be true | correction_runtime.py:1452-1478 |
| A2 | `cloud_editor_disallowed`, `legacy_reference_bundle_disallowed`, reference rights/expiry `InputRefusalCode`s | cloud editor without `allow_cloud`; bad bundle | switch (`PS.allow_cloud` false) and invariant (rights) | RF if rights unclear | correction_runtime.py:790-807; reference_pipeline.py:18-36 |
| A3 | queue storage refusals ([`job-queue/1`](../../contracts/README.md#waiting-queue-job-queue1)), 408 timeout, 413, 422, 409, 401/403 | queue storage full or invalid | threshold (planner queue and queue storage limits, N067 r7) | none per edit class | correction_runtime.py; correction_jobs_api.py |
| A4 | `reference_binding_deadline_exceeded` | slow reference binding | threshold (N067 r7) | RF | correction_runtime.py |

### 1.3 Planning and coverage (outcome: needs_review unless noted)

| # | Gate and codes | Trigger | Control | Effect on quality target | Evidence |
|---|---|---|---|---|---|
| P1 | Coverage: `trusted_ledger_incomplete` (total 0, uncovered run >= `min_blocking_uncovered_run_units`, uncovered fraction > `max_uncovered_unit_fraction`) | long or odd prompts | threshold (run 1 in dev, decision 93; fraction 0.34 default, not set by a decision) | long multi-clause prompts (NG, TX, EV) may stop at planning | requirement_ledger.py:851-890; N067 r1.x |
| P2 | Planner failure: `planner_execution_failed`, `planner_incomplete`, `planner_identity_mismatch`, `planner_deadline_exceeded`; Gemini fallback only if `allow_cloud` and `gemini_fallback.enabled` | Qwen response/schema/domain failure after one repair | threshold (`execution.max_extra_vlm_calls` 1) and switch (`allow_cloud`) | any class if a 2B VLM fails twice | requirement_planner.py:481-587; correction_gate.py:200-382 |
| P3 | Audit: `audit_execution_failed`, `audit_execution_invalid`, `audit_plan_invalid`, `reconciliation_missing|mismatch`, `placement_provenance_missing` | invalid audit output | invariant (evidence binding) | any class | correction_gate.py:200-382 |
| P4 | Reconciliation: `observation_schema_invalid`, `observation_ledger_mismatch`, `observation_requirement_*`, `edit_requirement_invented`, `observation_semantic_conflict`, `observation_dependency_conflict`, `observation_recommendation_conflict`, `observation_edit_coverage_incomplete`, `audit_requirement_semantics_changed` | Qwen output disagrees with the trusted ledger | invariant (trusted ledger rule) | any class | requirement_reconciliation.py:115-244 |
| P5 | `observation_unresolved`: any UNVERIFIABLE or NOT_APPLICABLE requirement status | Qwen cannot tell | invariant (no guess); no threshold | TX (small text), EV, SP, CT: a "cannot tell" stops the whole plan | requirement_reconciliation.py:115-201; observation_audit.py:512-641 |
| P6 | Violated requirement with no proposal, or scope needs_human / already_ok: "no safe automatic edit" | scope not mappable | invariant | NG, GL, any non-localizable fix | observation_audit.py:512-641 |
| P7 | `whole_image` not offered; a proposed whole_image scope raises `ObservationAuditError` | `PS.allow_global_edit` false (default) | switch (`PS.allow_global_edit`, default false) | GL: the planner cannot propose a global edit by default | observation_audit.py:240-241, 404-452 |
| P8 | AuditPlan validator: global use needs `allow_global_edit`; INTERACTION, RELATION, RESHAPE_POSE need `allow_layout_change` / `allow_pose_change` | plan uses those ops | switch (`PS.allow_layout_change`, `PS.allow_pose_change`, default false) | SP (relation), EV (action), pose edits | audit_plan.py:644-686 |
| P9 | Placement: `placement_not_permitted` (proposal only under `review_required`), `placement_kind_unsupported`, `placement_negative_requirement`, `placement_count_unestablished`, `placement_relation_*`, `placement_size_out_of_bounds`, `placement_touches_protected`, `placement_occlusion_exceeded`, `placement_scale_implausible`, others (21 codes) | add-object request | policy (`PS.placement_approval`, default `review_required`) plus thresholds (occlusion 0.2 dev / 0.3 H200, scale ratio 3.0, box bounds, reply protocol bound `MAX_ADDED_INSTANCES` 64; decision 278 removed the 8 cap) | MO, CT, SP: every added object stops for review by default; only ADD with one group becomes a reviewable proposal | audit_service.py:445-550; observation_audit.py:1470-1497 |
| P10 | Single placement group for F4 and the closed grammar (`MAX_AUTONOMOUS_PLACEMENT_GROUPS = 1`); automatic `vlm_reading` places up to `max_placements_per_audit` kinds, accepted only together (`placement_not_attempted`, `placement_boxes_overlap`, `placement_target_ambiguous`) | more than one group (F4) or one refused kind | invariant (no partially resolved audit becomes a proposal or edit) | CT with several objects of different kinds | audit_service.py `_place_missing_objects`; observation_audit.py `_placement_groups`, `_cross_kind_refusal` |
| P11 | `_UNPLACEABLE_KINDS = {NEGATIVE, GLOBAL}` | NG or GL requirement needs an added object | invariant | NG, GL | observation_audit.py:853 |
| P12 | `pre_review_check` FLUX preflight, one code per outcome (n7fx3; generic since n7gen1, decision 994: the family is `model_family` in the evidence, stored old spellings are read through `stored_prompt_budget_code`): `prompt_characters_exceeded` (length over `max_prompt_characters`), `prompt_tokens_exceeded` (token count over `prompt_contract.max_prompt_tokens`), `prompt_compile_failed` (compile or tokenizer exception); a plain `False` still gives `prompt_budget_unsupported`. `PreEditorOutcome.prompt_preflight` persists the measured characters, tokens, both limits (profile values) and the exception class | FLUX prompt too long or uncompilable | threshold (FLUX prompt budget, N067 r3; limits are profile values) | long prompts on FLUX | correction_gate.py `PromptPreflightEvidence`; correction_production.py `_flux_route_budget_measure` |
| P13 | Mandatory human plan review: an EDIT outcome always becomes `AWAITING_PLAN_REVIEW` / `reviewed_replay_required` | every edit plan | none found: no config switch (unconfirmed absence beyond grep) | all classes: no job runs unattended | correction_gate.py:200-382; correction_runtime.py:1079-1129 |
| P14 | Preserve list capped at 6 items (`MAX_PRESERVE_ITEMS`) | more satisfied requirements | invariant (hardcoded, not a user decision) | CT/AT: a long list of facts to preserve is truncated | observation_audit.py |

### 1.4 Support, mask and placement (outcome: unsupported / needs_review / conflict)

| # | Gate and codes | Trigger | Control | Effect on quality target | Evidence |
|---|---|---|---|---|---|
| M1 | `editor_capabilities_unavailable`, `mask_transport_unavailable`, `envelope_transform_unqualified` | editor lacks capability | invariant (capability truth) | RF/MO on routes without mask or refs | support_assembly.py:453-547 |
| M2 | `support_evidence_missing|stale`, `protected_evidence_incomplete`, `sam_frozen_preview_missing`, `sam_provenance_unavailable|mismatch`, `support_preview_unconfigured` | evidence incomplete | invariant (evidence binding) | all local classes | support_assembly.py:453-547, 550-850 |
| M3 | `layout_change_not_permitted` | layout op without allow | switch (`PS.allow_layout_change`, default false) | SP, EV | support_assembly.py:453-547 |
| M4 | `pixel_exact_unsupported` | mode pixel_exact, `supports_pixel_exact` false (always, nothing sets `pixel_exact_evidence`), and not (composite and no global region) | policy (`policy.preservation_mode`, default pixel_exact) | GL always; every local edit on `native_only` routes (H200 profile) | support_assembly.py:499-509; editor_contracts.py:454-458 |
| M5 | `placement_evidence_missing`, `placement_not_permitted`, `placement_support_dilation_forbidden`, `placement_authority_stale`, `placement_host_contact_unconfigured` | placement without approval | policy (`PS.placement_approval`) | MO, CT | support_assembly.py:510-534, 550-850 |
| M6 | `global_evidence_missing`: reviewer must list region in `approved_global_region_ids` | global region without human approval | policy (`allow_global_edit`) plus human review | GL | support_assembly.py:512-513; correction_review_operator.py:362, 465 |
| M7 | `global_edit_not_permitted` | global region, allow false | switch (`PS.allow_global_edit`) | GL | support_assembly.py:533-534 |
| M8 | `sam_query_limit_exceeded` (64), `region_selection_undefined` | many queries | invariant (hardcoded 64) | CT with many instances | support_assembly.py |
| M9 | `sam_no_candidates`, `sam_review_required`, `sam_candidate_invalid`, `sam_resource_limited`, `sam_executor_unavailable`, `sam_startup_timed_out`, `sam_execution_failed`, `sam_frozen_preview_invalid` | SAM finds nothing or is unsure | threshold (SAM score and area thresholds, N067 r2) | AT, TX (small), MO host region | support_assembly.py:550-850 |
| M10 | Plural: `plural_candidate_limit_exceeded` (`support_preview.max_plural_candidates`), `plural_candidate_set_mismatch`, `plural_candidate_approval_incomplete`, `all_instances_not_authorized`, `candidate_approval_incomplete` | CT with several instances | threshold (`max_plural_candidates`) plus human approval | CT, AT on groups | support_assembly.py:550-850 |
| M11 | Host and visibility: `support_empty_host_intersection`, `support_insufficient_host_contact`, `support_no_visible_support`, `support_ambiguous_visible_candidates`, `interaction_envelope_not_approved`, `envelope_*` | support does not meet host | threshold (`min_host_contact_fraction`, default >= 0.1) | MO, SP | support_assembly.py:550-850 |
| M12 | `protected_support_conflict` (conflict), `protected_evidence_invalid` | support overlaps protected | invariant (protected region safety) | AT/MO near preserved objects | support_assembly.py:550-850 |
| M13 | References: `references_unsupported`, `reference_limit_exceeded`, `reference_role_unsupported`, `reference_binding_ambiguous`, `reference_hash_mismatch`, `reference_assignment_mismatch`, `reference_image_invalid`, `reference_evidence_scope_mismatch`, `reference_rights_review` / `reference_rights_rejected` | references used | invariant (rights, hashes) and capability (SDXL 0, FLUX 0, Qwen 2 refs) | RF: unsupported on SDXL and FLUX | support_assembly.py:910-1012; local_editor.py:458-503; flux2_editor.py:484-512; qwen21_editor.py:627-689 |
| M14 | `support_cancelled`, `support_deadline_expired` | cancel, deadline | threshold (support timeout, N067 r7) | none | support_assembly.py |
| M15 | Route authorization: `candidate_route_authorization_required` | no valid authorization | invariant (human gate) | all classes | candidate_coordinator.py:357-375; correction_runtime.py:1131-1180 |

### 1.5 Editor execution (outcome: failed / unsupported / not_completed / timed_out)

| # | Gate and codes | Trigger | Control | Effect on quality target | Evidence |
|---|---|---|---|---|---|
| E1 | Binding: `edit_request_*_mismatch`, `preservation_strategy_mismatch`, `edit_support_missing` | inconsistent request | invariant | none | correction_pipeline.py:626-637, 1097-1115, 1454-1494 |
| E2 | Preflight `editor_support_issues`, `SOURCE_GEOMETRY_UNSUPPORTED`, `REFERENCE_GEOMETRY_UNSUPPORTED` | image size, aspect, pixel budget | threshold (editor limits, N067 r3, r6) | large source images on SDXL | correction_pipeline.py:456-476, 1221-1245; local_editor.py:458-503 |
| E3 | `composite_resolution_unsupported` for a global edit on composite route | source over `max_resolution` | threshold (route `max_resolution`) | GL on large images | correction_pipeline.py:641-654 |
| E4 | Composite precall: `composite_canvas_unsupported`, `composite_support_mask_mismatch`, `composite_support_mask_empty` (NO_OP), `composite_support_mask_full`, `composite_route_output_color_mismatch` | mask empty, full, or color mismatch | invariant (pixel integrity) | AT/MO with tiny masks; a full mask is refused for local edits | correction_pipeline.py:1117-1158; deterministic_composite.py:164-217, 914-915 |
| E5 | `reference_aspect_distorted` (unsupported), `reference_downscale_failed` | reference geometry | threshold (`reference_max_pixels`) | RF | correction_pipeline.py `_cap_references` |
| E6 | `instruction_compile_failed`, `compiled_instruction_invalid` | prompt compile | invariant | none | correction_pipeline.py:769-1095 |
| E7 | Editor terminal: `editor_unsupported`, `editor_failed`, `editor_provider_blocked`, `editor_cancelled`, `editor_timed_out`, `editor_execution_failed`, `editor_result_invalid`, `editor_result_*_mismatch`; editor codes `resource_limited`, `setup_required`, `output_too_large`, `cleanup_failed` | runtime fault | threshold (editor deadline, N067 r7) | none per class | correction_pipeline.py:1503-1566 |

### 1.6 Technical verification (outcome: failed / needs_review / not_completed)

| # | Gate and codes | Trigger | Control | Effect on quality target | Evidence |
|---|---|---|---|---|---|
| T1 | Source digest, candidate size, digest, header, decode, mime, canvas mismatch (failed) | corrupt or mismatched output | invariant | none | technical_verifier.py (verify_raw_candidate) |
| T2 | Mode or size differs from source (needs_review) | candidate mode not in L, LA, RGB, RGBA | invariant | none | technical_verifier.py:364-394 |
| T3 | `SOURCE_REUSE`: candidate equals source or `changed_pixels == 0` (not_completed) | editor returned no change | threshold (`pixel_change_threshold`, default 0, no decision) | subtle AT edits count as no change only if literally identical | technical_verifier.py:402-409 |
| T4 | `OUTSIDE_SUPPORT_CHANGES`: ratio above `max_outside_support_change_ratio` (not_completed) | editor changes pixels outside mask | threshold (default 0.02 H200, no decision); N067 r4.6; NOT_APPLICABLE for global edits | local edits on `native_only`: SDXL inpaint and FLUX may drift; Qwen (no mask) regenerates whole frame so likely fails | technical_verifier.py:431-480 |
| T5 | Local edit without support mask (needs_review) | missing mask | invariant | Qwen unless `verify_with_diagnostic_support` | technical_verifier.py:437-443; correction_composition.py |
| T6 | `PROTECTED_REGION_CHANGES` above `max_protected_change_ratio` (not_completed) | protected mask present | threshold (0.0); inert: no production code sets `protected_mask_png` (grep) and operator review refuses non-empty protected masks | none today (reasoned) | technical_verifier.py:488-530; correction_composition.py; correction_review_operator.py:440 |
| T7 | `technical_verifier_failed`, `technical_provenance_mismatch` | fault | invariant | none | correction_pipeline.py |
| T8 | Composite final check: zero outside-mask mismatch, `composite_refused`, `composite_failed`, `composite_final_verifier_failed`, `composite_verification_failed` | composite fault | invariant (decision 19; thresholds fixed 0 / 0.0, safety-bound) | none | correction_composition.py:213-217; correction_pipeline.py:1306-1336 |
| T9 | Result gate `pixel_exact_evidence_unavailable` after the editor call | pixel_exact without `exact_evidence` | policy (`preservation_mode`) | GL and any `native_only` route (see 2) | result_gate.py:106-111; correction_pipeline.py:1037-1041 |

### 1.7 Visual verification (outcome: failed / needs_review)

| # | Gate and codes | Trigger | Control | Effect on quality target | Evidence |
|---|---|---|---|---|---|
| V1 | `visual_verifier_timeout|unavailable|output_invalid`, `visual_json_invalid`, `visual_image_count_exceeded` (66), `visual_image_transfer_refused` (closed `image_transfer_*` reason; input property, never escalated), `visual_prompt_too_large` (294,912 B), `visual_input_binding_mismatch`, `visual_qwen_failed`, `visual_verifier_failed`, `visual_report_invalid` | VLM fault or budget | threshold (`vision.*`: timeout 90 s, max images 66, prompt bytes) | many requirements or references push images/prompt over budget | visual_verifier.py; visual_composition.py |
| V2 | "cannot tell" gives UNVERIFIABLE; "no" gives VIOLATED; "something else damaged" gives UNCERTAIN issue | 2B model answers | invariant (protocol); no threshold | TX, CT, SP, EV: hard for a 2B verifier to confirm; uncertainty blocks | observation_verify.py:35-55, 205-292 |
| V3 | Independence: `visual_evidence_not_independent` when planner and verifier (provider, model) are equal or source is Luna simulation | all-Qwen profile | invariant (no self-grading); no key | every class: `passed_automated_checks` unreachable on an all-Qwen profile; blocks automatic acceptance (reasoned, not run) | verification_contracts.py:255-267; visual_composition.py:567; correction_review_operator.py:698; result_gate.py:208-226 |

### 1.8 Result gate and review (outcome: see column)

| # | Gate and codes | Outcome | Trigger | Control | Effect on quality target | Evidence |
|---|---|---|---|---|---|---|
| R1 | `candidate_execution_failed|unsupported` | failed / unsupported | upstream | invariant | none | result_gate.py:102-105 |
| R2 | `technical_verification_failed|candidate_rejected|evidence_unresolved` | failed / not_completed / needs_review | T-gates | threshold (via T) | see T | result_gate.py:115-132 |
| R3 | `visual_verification_missing` | needs_review | no visual report | invariant | none | result_gate.py:135-140 |
| R4 | `verification_requirement_coverage_invalid`, `verification_preservation_coverage_invalid`, `verification_applicability_invalid`, `verification_provenance_mismatch` | failed | binding/coverage faults | invariant | none | result_gate.py:144-152, 236-254 |
| R5 | `mandatory_visual_failure` with `mandatory_requirement_failed`, `mandatory_preservation_failed`, `blocking_new_issue` | not_completed | VLM says violated | invariant (mandatory means mandatory) | GL: "preserve" texts conflict with a season or time change; AT: preserved neighbours misjudged | result_gate.py:172-180 |
| R6 | `mandatory_requirement_unverifiable`, `mandatory_preservation_unverifiable`, `optional_check_unresolved`, `verifier_uncertainty` (any uncertainty), `verifier_disagreement` (escalation disagreement record, decision 242), `uncertain_new_issue`, `visual_evidence_not_independent` | needs_review | any UNCERTAIN/UNVERIFIABLE | invariant; no tolerance threshold | all classes | result_gate.py:208-226 |
| R7 | Candidate review: `candidate_review_required` (AWAITING_CANDIDATE_REVIEW) for every candidate unless `review.mode == automatic` and passed and route production-eligible | needs_review | default | policy (`review.mode`, default `policy_selectable`; only AUTOMATIC is ever compared, so `always_review` and `policy_selectable` behave the same, reasoned) | all classes: human accepts every result | candidate_coordinator.py:561, 604-616; config.py:4199-4203 |
| R8 | Automatic acceptance needs independent visual evidence and bound composite evidence; `composite_evidence_unbound` for a global raw candidate | needs_review | automatic mode | invariant | GL never auto-accepts | candidate_coordinator.py:584-603, 906-973 |
| R9 | Retry: next route only after proven pre-call UNSUPPORTED or SOURCE_REUSE-only failure; else `candidate_outcome_not_retry_safe` (needs_review); `candidate_routes_exhausted` | needs_review | other failures | invariant (retry safety) | an outside-support not_completed is not retried on the next route | candidate_coordinator.py:1346-1389 |
| R10 | `candidate_rejected_by_review`, `placement_candidate_rejected`, `evaluation_candidate_not_production_eligible` | advance / reject | human or route status | invariant | none | candidate_coordinator.py `review_candidate` |
| R11 | Coordinator faults: `candidate_support_probe_failed`, `candidate_support_mask_empty`, `candidate_deadline_*`, `job_deadline_exceeded` (timed_out), `candidate_outcome_ambiguous`, `candidate_job_identity_mismatch` (failed), cancel | fault | invariant / threshold (deadlines N067 r7) | none | candidate_coordinator.py |
| R12 | `_stop_result`: `cancellation_requested` (cancelled), `deadline_exceeded` (timed_out), `execution_control_failed` (failed) | control | invariant | none | correction_pipeline.py:1338-1401 |

### 1.9 Cleanup (outcome: failed)

| # | Gate and codes | Trigger | Control | Effect | Evidence |
|---|---|---|---|---|---|
| C1 | `candidate_cleanup_failed`, editor `cleanup_failed` | lifecycle release fails | invariant (lifecycle, CLAUDE.md s8) | none | candidate_coordinator.py; qwen21_editor.py |
| C2 | `result_gate_failed`, `result_gate_output_invalid` | gate output invalid | invariant | none | correction_pipeline.py:769-1095 |

## 2. Global edit trace ("make it winter at dusk")

Default: `preservation_mode` pixel_exact, `allow_global_edit` false. All `reasoned`.

| Step | Result | Evidence |
|---|---|---|
| Planning | `whole_image` not offered to Qwen and a whole_image scope is rejected. The GLOBAL requirement gets needs_human or a local scope, `assemble_audit_plan` gives REVIEW, job ends NEEDS_REVIEW `planning_requires_review`. No editor call | observation_audit.py:240-241, 404-452, 584-609; correction_gate.py:326-333; correction_runtime.py:1101 |
| Hand-built global plan | fails AuditPlan validation | audit_plan.py:680-681 |
| If a global plan were injected | support preflight returns UNSUPPORTED `pixel_exact_unsupported` on every route (SDXL, FLUX.2 Klein, Qwen, composite or native_only) because `composite_exact` is false with a global region and `supports_pixel_exact` is false everywhere; then `global_evidence_missing`, `global_edit_not_permitted` | support_assembly.py:499-513, 533-534 |
| Composite routes, global | `composite_route = is_composite and not global`, raw candidate kept (decision 19); UNSUPPORTED `composite_resolution_unsupported` if over `max_resolution` | correction_pipeline.py:640-654 |
| Past support, pixel_exact | result gate UNSUPPORTED `pixel_exact_evidence_unavailable` after the editor call | result_gate.py:106-111; correction_pipeline.py:1037-1041 |
| `pixel_exact` + `native_only` (H200 profile) | every edit, local or global, is UNSUPPORTED `pixel_exact_unsupported`, unless requests override the mode | support_assembly.py:499-509; linux-h200.yaml:635, 651 |

With `preservation_mode` semantic and `allow_global_edit` true (request and deployment both; `correction_runtime.py:1465`):

| Step | Result | Evidence |
|---|---|---|
| Planning | `whole_image` offered; plan has `region_whole_image` / `edit_whole_image`; `preserve_content` from satisfied requirement texts (max 6) or default. Mandatory plan review and route authorization still apply | observation_audit.py:240-241, 512-641; correction_gate.py |
| Support | pixel_exact check skipped. Reviewer must list region in `approved_global_region_ids` else `global_evidence_missing`; `protected_evidence_complete` must be attested. Support is a full-canvas box mask | support_assembly.py:499-513, 329-335; correction_review_operator.py:362, 465 |
| Editor | raw candidate on all routes (no composite) | correction_pipeline.py:640 |
| Technical | outside-support check NOT_APPLICABLE; protected check NOT_APPLICABLE (no protected mask in production); `SOURCE_REUSE` and canvas/digest checks still apply | technical_verifier.py:431-436, 488-493 |
| Visual and result gate | a mandatory preservation goal answered "no" gives not_completed `mandatory_preservation_failed`; any uncertainty gives needs_review; `visual_evidence_not_independent` on all-Qwen profile | result_gate.py:172-226 |
| Review | always `AWAITING_CANDIDATE_REVIEW`; `composite_evidence_unbound` blocks automatic acceptance | candidate_coordinator.py:584-616 |

Answer to the three named gates: outside-support ratio and protected-change ratio do not apply to a global edit; global evidence approval does (`global_evidence_missing`); `allow_global_edit` is required in both places.

## 3. Counts (rows above; a row with two classes counts under its first)

| Control | Count | Rows |
|---|---|---|
| invariant | 55 | S1-S6, S8, S11, A2 (rights), P3-P6, P10, P11, P14, M1, M2, M8, M12, M13, M15, E1, E4, E6, T1, T2, T5, T7, T8, V2, V3, R1, R3-R6, R8-R12, C1, C2 and others (approximate; split rows grouped) |
| threshold | 19 | S9, A3, A4, P1, P2, P12, M9-M11, M14, E2, E3, E5, E7, T3, T4, T6, V1, R2 |
| switch | 6 | S7, P7, P8, M3, M7, A1 (policy flags) |
| policy | 6 | P9, P13 (none found, listed separately), M4, M5, M6, T9, R7 |

Counts are approximate because several rows group codes; the table is the source of truth.

## 4. Defaults no user decision in DECISIONS_INDEX sets

| Default | Value | Note |
|---|---|---|
| `policy.preservation_mode` | pixel_exact | decision 187 will change it to semantic; main still pixel_exact (config.py:4037, contracts.py:83). Deployment `PolicySettings.preservation_mode` has no consumer in `src` (grep) |
| `review.mode` | policy_selectable | same as always_review in code (candidate_coordinator.py:561, 606) |
| `max_outside_support_change_ratio` | 0.02 (H200) | decides all native_only local edits |
| `pixel_change_threshold` | 0 | |
| `max_protected_change_ratio` | 0.0 | inert today |
| Placement thresholds | occlusion 0.2/0.3, scale 3.0, box bounds, host contact | decisions 123, 124b, 148 cover the guard, not these values |
| `execution.max_extra_vlm_calls` | 1 | |
| `max_uncovered_unit_fraction` 0.34, `max_atomic_excerpt_units` 4 | | decision 93 covers only the run length |
| Independence rule | no key | verification_contracts.py:255-267 |
| `MAX_PRESERVE_ITEMS` 6, SAM query cap 64, `MAX_ADDED_INSTANCES` 64 (protocol-bound, was 8) | hardcoded | |
| `policy.placement_approval` review_required | | partly covered by 124b/180 |

## 5. Gates most likely to block legitimate R3-E2E edits (reasoned)

1. V3 `visual_evidence_not_independent`: all classes, no automatic pass on an all-Qwen profile.
2. P13 and R7: human plan review and candidate review on every job.
3. GL: P7, M4, M6, R5 (default policy refuses it end to end).
4. MO and CT: P9, P10, M5 (placement under review_required, one group).
5. NG and GL requirements: P11, P6.
6. TX, EV, SP: P5, V2, P8, M3 (uncertainty or layout permission).
7. RF: M13 (SDXL and FLUX have no reference slots).
8. AT: M9, M10, T4 (SAM review, plural approval, outside-support drift on native_only).

## 6. Unverified

- U1 No config switch for plan review (P13): only grep and code read; no test run.
- U2 Gate counts in section 3 are approximate.
- U3 `always_review` equals `policy_selectable` is from comparison sites only.
- U4 Nothing run: ruff, mypy, tests are `not_run` (documentation only).
- U5 Line numbers are from main at f5143d2; a few rows cite a function without a line.
Update 2026-10-14 (R3-POLICY-CHOICES, decisions 319-321, 329; [task](../../tasks/archive/closed-20261231/R3_POLICY_CHOICES_TASK.md)): an optional check that is UNVERIFIABLE or VIOLATED is an optional gate: `block` (review) or `advisory` (pass with `optional_checks_advisory`) by `correction.review.optional_*_policy`; a partial result never passes (`completed_unverified`). See [verification](../verification.md#optional-checks-and-partial-result-r-257-decisions-3193-3213-329).

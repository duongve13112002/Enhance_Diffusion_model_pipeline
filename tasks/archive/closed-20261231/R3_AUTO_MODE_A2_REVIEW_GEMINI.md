> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Delta Review of R3-AUTO-MODE Attempt a2

## Opened Files
- `notes/a1-review-claude.md`
- `notes/a1-review-gemini.md`
- `notes/a2-brief.md`
- `notes/a2-handoff.diff`
- `src/a2-src.diff`
- `src/a2-tests.diff`

## 1. Verdict
**PASS** — All a1 findings and fix-list items are resolved as classes. The allowlist invariant holds across all lifecycle paths (no human-wait states). Cancel/deadline precedence and ETag compare-and-set are enforced at all coordinator exit sites. R-189 authorization scope is strictly bounded (no widening). R-192 records `deployment_attests_no_masks` with `config_sha256` while `refuse` fails closed. No P0–P2 defects found in changed lines.

## 2. a1 Findings and Fix-List Item Audit
| Item | Fixed as Class? | Diff File & Hunk | Tracked Test Name | Sibling Forms Open? |
|---|---|---|---|---|
| F1 Ranking ignores mandatory flags (P2) | Yes | `correction_pipeline.py:330,2206`, `candidate_coordinator.py:2149`, `automatic_review.py:205-231,251-297,310-333` | `RS::test_ranking_counts_satisfied_mandatory_checks_not_optional_ones`, `RS::test_a_violated_optional_check_is_not_a_mandatory_defect`, `RS::test_an_optional_preservation_failure_is_recorded_but_not_a_defect`, `RS::test_a_report_without_matching_frozen_registries_is_excluded_never_guessed`, `RS::test_property_the_winner_has_most_mandatory_satisfied_and_ignores_input_order` | None. Swept across ranking, defect reasons, disposition, and report parsing. |
| F2 Reviewed-fork child in human-wait state (P2) | Yes | `automatic_review.py:110`, `correction_review_operator.py:1339,1557,2503`, `correction_runtime.py:504,565,672` | `M::test_the_operator_refuses_a_reviewed_fork_under_an_automatic_profile`, `M::test_restart_settles_a_pre_existing_fork_child_without_a_person`, `M::test_reviewed_fork_and_placement_lineage_are_not_minted_over`, `RC::test_runtime_refuses_a_reviewed_fork_under_an_automatic_profile`, `RC::test_import_of_a_queued_automatic_child_fails_it_with_the_gate_reason` | None. Refused at submit, operator fork, placement child fork, import, mint, and restart recovery. |
| F01/F4 & F02 & `max_recovery_jobs` Resting jobs never settle (P2) | Yes | `correction_jobs.py:2887,2927,2990,3013`, `correction_jobs_api.py:413,470` | `RC::test_f02_more_resting_jobs_than_dispatcher_capacity_all_settle`, `RC::test_f02_resting_backlog_beyond_the_recovery_bound_settles_in_batches`, `RC::test_f02_a_cancel_requested_resting_job_ends_cancelled_without_a_mint`, `RC::test_f02_restart_runs_each_resting_job_exactly_once`, `RC::test_f02_a_failing_settlement_is_failed_closed_and_never_aborts_recovery`, `RC::test_recovery_of_more_interrupted_automatic_jobs_than_the_bound_settles_all` | None. Keyset cursor scan drains resting and ambiguous jobs; capacity check counts only non-automatic runnable jobs. |
| F03/F5 Cancel/deadline masked as FAILED; stale ETag lost (P2) | Yes | `automatic_review.py:478,488`, `candidate_coordinator.py:441-975`, `correction_runtime.py:1346,1374`, `correction_jobs.py:2952,3013` | `RS::test_cancellation_wins_over_every_settling_gate`, `RS::test_an_expired_deadline_ends_timed_out_except_for_a_hard_refusal`, `RS::test_a_deadline_without_a_deliverable_candidate_times_out`, `RS::test_a_stale_etag_is_a_conflict_never_an_overwrite`, `RC::test_cancel_before_the_mint_ends_cancelled_and_never_mints`, `RC::test_deadline_before_the_mint_ends_timed_out_and_never_mints`, `RC::test_cancel_during_the_mint_wins_over_the_mint_outcome`, `RC::test_deadline_during_the_mint_times_out_except_for_a_hard_refusal`, `RC::test_cancel_during_the_editor_run_is_not_masked_by_a_later_gate`, `RC::test_a_cancel_between_decision_and_settlement_is_not_overwritten`, `RC::test_recovery_of_an_interrupted_cancelled_job_ends_cancelled`, `RC::test_recovery_of_an_interrupted_expired_job_ends_timed_out_or_unverified` | None. Precedence centralized; cancel -> `CANCELLED`, deadline -> `TIMED_OUT` (or `COMPLETED_UNVERIFIED` if candidate deliverable). |
| F3 Minted authorization expiry tautology (P3) | Yes | `automatic_review.py:152`, `correction_review_operator.py:1225`, `reviewed_authorizations.py:1214` | `M::test_mint_registers_a_bounded_automatic_authorization_idempotently`, `RS::test_property_a_grant_never_outlives_the_job_deadline_or_destination_rights`, `RS::test_grant_expiry_picks_the_earlier_bound` | None. Shared `automatic_grant_expiry` computes `min(destination_expiry, deadline_at)` for stored record and validation. |
| F6 Settle leaves CANDIDATE_RUNNING; extra unverified edges unguarded (P3) | Yes | `correction_jobs.py:1369`, `automatic_review.py:499` | `RS::test_unverified_delivery_needs_a_retained_reviewable_production_candidate`, `RS::test_settlement_never_leaves_the_job_running_when_the_store_refuses_delivery` | None. Store enforces `(reviewable, production_eligible, evaluation_only) == (1, 1, 0)`; refusal falls back to FAILED with `candidate_not_deliverable`. |
| F7 Reserved reviewer id only closed on one path (P3) | Yes | `automatic_review.py:43,161`, `correction_review_operator.py:1023,1547,2489,2750` | `M::test_no_human_path_accepts_a_reserved_reviewer_or_authorization_id`, `RS::test_property_every_spelling_of_the_automatic_namespace_is_reserved`, `RS::test_unicode_and_case_variants_are_reserved`, `RS::test_ordinary_human_identities_are_not_reserved` | None. `is_reserved_reviewer_id` (NFKC + casefold check of `automatic-mode` and `auto-` prefix) checked before storage on all 4 human paths. |
| F04 Legacy rows with `candidate_review_mode IS NULL` | Yes | `R3_AUTO_MODE_TASK.md:99-102` (handoff boundary docs) | `RS::test_legacy_rows_without_a_frozen_mode_keep_their_human_states` | None. Immutable boundary: NULL rows keep frozen non-automatic mode and are ignored by automatic recovery. |
| 9 Mutants M2/M3, chained mint, property settings, gate coverage | Yes | `test_automatic_mint.py:351,413,450,559`, `test_automatic_coordinator.py:64,188,202`, `test_automatic_recovery_and_stops.py:1854` | `M::test_the_mint_never_reuses_a_grant_it_did_not_write` (M2), `M::test_the_mint_refuses_a_route_that_is_not_production_eligible` (M3), `M::test_the_mint_refuses_an_evaluation_only_route`, `M::test_the_real_mint_chains_through_authorize_automatically_to_candidate_queued`, `M::test_the_real_mint_never_covers_more_than_the_configured_route_bound`, `K::test_routes_exhausted_before_any_attempt_fail_with_gate_g10`, `K::test_global_candidate_that_needs_review_is_never_a_pass_gate_g18`, `K::test_unprovable_composite_evidence_is_a_durable_g21_hard_refusal`, `RC::test_planning_outcome_ambiguous_settles_with_gate_g04` | None. M2/M3 killed; Hypothesis max_examples caps removed; real mint tested; gates G04, G10, G15, G18, G20, G21 covered (G33 not_run justified). |
| 10 Literal audit rows | Yes | `R3_AUTO_MODE_TASK.md:41-52` (audit table delta) | Associated unit tests | None. Retained literals classified as configurable, protocol-bound, or safety-bound. |
| R-192 / Q1 Decision 215 `deployment_attests_no_masks` | Yes | 5 config profiles, `automatic_review.py:120`, `correction_review_operator.py:1511` | `M::test_every_committed_automatic_profile_declares_the_deployment_attestation`, `M::test_a_committed_profile_declaration_mints_and_queues_the_job`, `M::test_refuse_still_fails_closed_for_every_automatic_job`, `test_automatic_config.py::test_committed_profiles_default_to_automatic_with_explicit_keys` | None. 5 profiles set declaration; recorded with config hash in grant and `REVIEWED_PLAN`; `refuse` fails closed (G28). |

## 3. Allowlist Invariant
No automatic job can rest in or end in a human-wait state (`NEEDS_REVIEW`, `AWAITING_*`). Verification across the 5 lifecycle paths:
- **Recovery after restart:** `automatic_resting_jobs` keyset-paginates all resting automatic rows (including `cancel_requested`); `_settle_resting_automatic_locked` drains them to terminal or `CANDIDATE_QUEUED` before capacity check; ambiguous jobs drain via `_recover_automatic_ambiguous`. None stranded.
- **Cancel during settle:** `_settle_once` evaluates `cancel_requested` first -> transitions directly to `CANCELLED` (`cancellation_acknowledged`). Stale snapshot triggers `CorrectionJobConflictError`, handled without entering human states.
- **Deadline during mint:** Pre-mint and post-mint checks in `authorize_automatically` catch expired deadlines and transition to `TIMED_OUT` (`job_deadline_exceeded`) via `settle_automatic_exit`.
- **Reviewed forks:** Operator fork, placement child fork, submit, and import paths refuse automatic jobs immediately with `automatic_reviewed_fork_unavailable` (G36); existing resting fork children fail on restart recovery.
- **Old rows (`candidate_review_mode IS NULL`):** Immutable boundary; rows keep frozen non-automatic mode, bypassed by automatic queries.
Reachable human-wait state: **None (No P1 defect).**

## 4. Cancel and Deadline Precedence & Coordinator ETag Checks
In `src/a2-src.diff`, exactly 19 exit sites exist in `CandidateCoordinator` and 2 exit sites in `correction_runtime.py` (total 21 exit sites).
Coordinator exit sites found in diff:
1. `G10` (`candidate_routes_exhausted`, line 527) — `expected_etag=job.etag`
2. `G09` (`candidate_route_authorization_required`, line 538) — `expected_etag=job.etag`
3. `G11` (`candidate_support_probe_failed`, line 550) — `expected_etag=running.etag`
4. `G12` (`candidate_routes_exhausted`, line 561) — `expected_etag=current.etag`
5. `G13` (`candidate_cleanup_failed`, line 572) — `expected_etag=current.etag`
6. `G14` (`candidate_outcome_ambiguous`, line 583) — `expected_etag=current.etag`
7. `G15` (`COMPOSITE_EVIDENCE_UNBOUND`, line 594) — `expected_etag=current.etag`
8. `G16` (`RELATION_CANDIDATE_REVIEW_REQUIRED`, line 605) — `expected_etag=current.etag`
9. `G17` (`PLACEMENT_FINAL_COUNT_REQUIRED`, line 613) — `expected_etag=current.etag`
10. `G18` (`first_code`, line 624) — `expected_etag=current.etag`
11. `G19` (`global_structure_authorization_unbound`, line 627) — `expected_etag=current.etag`
12. `G19` (`global_structure_evidence_unbound`, line 637) — `expected_etag=current.etag`
13. `G20` (`GLOBAL_STRUCTURE_CHECK_UNQUALIFIED`, line 649) — `expected_etag=current.etag`
14. `G21` (`COMPOSITE_EVIDENCE_UNBOUND`, line 658) — `expected_etag=current.etag`
15. `G22` (`evaluation_candidate_not_production_eligible` / route code, line 668) — `expected_etag=current.etag`
16. `G24` (`COMPOSITE_EMPTY_MASK_JOB_REASON`, line 677) — `expected_etag=current.etag`
17. `G34` (`result.reason_codes[0]`, line 687) — `expected_etag=current.etag`
18. `G23` (`candidate_outcome_not_retry_safe`, line 692) — `expected_etag=current.etag`
19. `G25` (`candidate_routes_exhausted`, line 704) — `expected_etag=current.etag`
Exit sites without ETag check: **None in `CandidateCoordinator`** (all 19 pass `expected_etag`; runtime passes `expected_etag` at G36 in lines 1280, 1298; unpassed G35 at line 1284 is unchanged fallback relying on bounded retry).

## 5. Authorization Scope R-189
No widening of authorization scope found in a2 hunks (No P0/P1):
- **Route & Capability:** Bounded by `automatic_route_bound(ordered, max_edit_rounds)`; re-validates `production_eligible` and `not evaluation_only`.
- **Expiry:** Strict tightening via `automatic_grant_expiry(destination_expiry, deadline_at) = min(...)`.
- **Job, Plan, Source, Config:** Strictly bound to `job_id`, `bundle.sha256`, `request_sha256`, and `config_sha256`. Cross-job replay rejected.

## 6. R-192 Deployment Attestation
- `deployment_attests_no_masks` is recorded in `AutomaticAuthorizationResult` (`protected_evidence`, `config_sha256`) and embedded into `REVIEWED_PLAN["automatic"]`.
- It cannot be minted or widened into mask/relation/plural/placement/count attestations (pure string configuration record).
- `refuse` remains valid and fails closed at the mint via G28 `AUTOMATIC_PROTECTED_EVIDENCE_UNATTESTED` (tested in `test_refuse_still_fails_closed_for_every_automatic_job`).

## 7. Evidence
- **Golden digests:** 5 profile pins in `test_auto_reference_off_golden.py` updated (`dev.yaml`, `linux-h200.yaml`, `correction.example.yaml`, `r1-gemini-planner-e2e.example.yaml`, `r1-white-mug-e2e.example.yaml`). Justified: config changed `automatic_protected_evidence` to `deployment_attests_no_masks` per Decision 215. The 4 non-automatic pins are unchanged.
- **Evidence-hashed modules:** 8 modules changed bytes (`automatic_review`, `candidate_coordinator`, `correction_jobs`, `correction_jobs_api`, `correction_pipeline`, `correction_review_operator`, `correction_runtime`, `reviewed_authorizations`). Justified: code changes implement bug fixes F1–F7. No module additions/removals; `runs/` reports remain un-rewritten and properly marked stale.

## 8. Other Defects in Changed Lines
- No P0, P1, or P2 defects in changed lines (no wrong terminal state, false pass, or unhandled crash).
- Non-blocking observation (P3): In `correction_runtime.py:1284`, `settle_automatic_exit` for G35 (`authorizer is None`, unchanged line) does not pass `expected_etag`, relying on `_MAX_SETTLE_ATTEMPTS = 3` loop.

## 9. What Could Not Be Checked
1. Live execution of commands / tests (`pytest`, `ruff`, `mypy`, slot limiter) due to strict review rules ("run no commands").
2. Real SQLite WAL concurrency contention and OS process crash recovery under multi-threading.
3. Live GPU execution and real model inference (SAM / Transformers `Sam3Model`).
4. G33 branch live execution (justified in handoff as registry recipe marker with no runtime emission site).
5. Unchanged files outside the specified diffs and note files.

## PM triage (2026-10-09)
- Gemini half PASS (static, no commands run); acceptance waits for the Sonnet QA delta review, which also checks the Haiku lead on `except CorrectionJobConflictError: continue` in `_recover_automatic_ambiguous`.
- P3 G35 settle without `expected_etag` (`correction_runtime.py:1284`, unchanged line): residual unless the Sonnet review shows a wrong outcome.
- Haiku checklist item 3 (unclassified literals: reason codes, gate ids, outcome strings, `(1, 1, 0)` tuple, `'automatic'` SQL filter, log event): PM fixes the audit rows at acceptance or the next attempt carries it.
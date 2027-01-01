> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-VERIFY-ESC task file (attempts 1 and 2)

## Task brief

- **Task name:** R3-GEN-VERIFY-ESC (R-243, "Nối vào sinh ảnh"), attempt 1.
- **Responsible role:** Developer (`sonnet-genverifyesc`).
- **Assigned model:** Claude Code, Claude Sonnet 5.5. **Effort:** high (high-risk trust boundary). **Skills:** none preloaded.
- **Objective:** extend the decision-236 Claude verification escalation to image generation under decisions 245 and 248.
- **Current status:** implemented, unstaged, in worktree `r3-gen-verifyesc` (branch `r3-gen-verifyesc-20261011`, base INT `d2b3d0f7`). Awaiting `opus-qa-high` plus Gemini review.
- **Scope and affected files:**
  - New: `src/image_correction/generation_verification_escalation.py`, `tests/unit/test_generation_verification_escalation.py`.
  - Changed: `generation_acceptance.py`, `verification_merge.py`, `visual_verifier.py`, `claude_visual_transport.py`, `visual_composition.py`, `generation_pipeline_runtime.py`, `generation_pipeline.py`, `config.py`; tests `test_generation_pipeline_runtime.py`, `test_generation_pipeline_config.py`, `test_generation_verification.py`.
- **Acceptance criteria:** pre-mortem invariant; decision 248 points 1-5 each pinned; shared cap with atomic reservation; ruff and mypy clean; delta tests only; 4-10 mutants.
- **Constraints:** Haiku 5.5 only, at most 3 calls per job, no live call, no network, no `.secrets`; hash-scope test unchanged.
- **What must not be repeated:** see Handoff.

### Research required before code

| Question | Answer source |
|---|---|
| How are the cap, day share and window enforced? | `claude_escalation.py`, `claude_call_ledger.py`, `tests/unit/test_claude_escalation.py` (decision 236, 245) |
| What does the per-check merge do? | `verification_merge.py` (decision 242) |
| What does a generation verdict bind? | `generation_acceptance.judge_candidate` and `visual_verifier.GenerationVerificationProvenance` |
| What are the attack classes? | `tasks/R3_GEN_VERIFY_ESC_PREMORTEM_GEMINI.md` |

### Configuration impact

All settings already exist (decision 236). No new key, no profile change; committed profiles (`configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/evaluation/r3-gen-8gb.example.yaml`, `configs/claude-vlm.example.yaml`) keep `claude.escalation.enabled: false`; the enabled form is `configs/overlays/claude-escalation.example.yaml` (`roles.verification.enabled: true`).
- The one load-time rule that changed: the old unconditional refusal of generation verification escalation (`GENERATION_VERIFICATION_ESCALATION_UNSUPPORTED`) is replaced by `GENERATION_VERIFICATION_ESCALATION_PROTOCOL` (`config.py`): an enabled `generation_pipeline` with the verification role on needs `verification.protocol == "observation_first_v1"`.

## Completion report

### Work completed

- **248.1 local first.** `accept_generation_candidates(..., escalation=None)` runs two phases. Phase 1 verifies all n candidates locally (`_verify_locally`). Phase 2 (`_escalate`) escalates only the top-ranked candidate whose local verification failed (`visual_verifier_unavailable|timeout|json_invalid|output_invalid`) or left a check UNVERIFIABLE, and only if it was not locally violated (`NOT_COMPLETED`). Other errors (preflight) are never escalated.
- **248.2 record.** `claude-generation-verification-disagreement-v1` (`verification_merge.write_generation_disagreement_records`): binds job, trigger, candidate index, candidate, ledger and references digests; no `source_sha256`.
- **248.3 stricter wins.** `merge_verification_payloads` unchanged for correction; SATISFIED vs VIOLATED merges VIOLATED with a record. A locally violated candidate is never escalated, so Claude cannot upgrade it.
- **248.4 automatic references.** Blocked in two layers: the driver (`claude_escalation_blocked_automatic_reference`, candidate stays `NEEDS_REVIEW`) and the verifier preflight (`claude_automatic_reference_not_qualified`).
- **248.5 / 245 shared cap and day share.** The same `ClaudeEscalationController` and `claude_call_ledger` as correction, planner and enhancer; `escalation_job_id` is the job id. No admission rule of its own was added.
- **Provenance.** `GenerationVerificationEscalation` label (trigger, local outcome and error code, local and Claude evidence ids, local provenance kept, filled and disagreeing checks). `GenerationVerificationProvenance` gains `verifier_provider_id` (qwen|claude-api), `verifier_runtime_revision`, `escalation`; a trusted verdict needs both verifiers trusted, a label, and no unlabelled Claude evidence. The final provenance keeps the candidate's own `request_id`.
- **`resolve_review` (generation only).** The merged recommendation is the stricter of the two, so a Claude fill would stay REVIEW forever. `merge_verification_payloads(..., resolve_review=True)` re-derives ACCEPT from REVIEW only when every check is SATISFIED, every preservation check PASSED and there is no uncertainty or issue. REJECT is never lifted. Default `False`: correction behaviour is unchanged.
- **Wiring.** `generation_pipeline_runtime.build_production_stages` composes the escalation only when `allow_cloud is True`; `generation_pipeline.verdict_summary` shows the `escalation` label. Import closure unchanged (lazy import; acceptance uses a Protocol).

### Result and evidence

| Check | Result |
|---|---|
| `ruff check` (changed files) | `All checks passed!` |
| `ruff format --check` (changed files) | `13 files already formatted` |
| `mypy src` | `Success: no issues found in 252 source files` |
| New `test_generation_verification_escalation.py` + runtime tests | 79 passed |
| Delta sweep (generation, verification, Claude, config, profile tests incl. `test_r3_gen_8gb_profile`, `test_auto_reference_off_golden`, `test_wp12_service_profiles`, `test_json_depth`, `test_evidence_hash_scopes`) | 3059 passed |
| Mutants (copied tree, focused tests, `-n 2`) | 11 run: 10 killed, 1 equivalent (below) |

Mutants: M1 escalate a locally violated candidate, M2 drop automatic-reference block, M3 `resolve_review` ignores local issues, M4 merge does not resolve review, M5 unlabelled Claude evidence accepted, M7 final provenance keeps Claude's request id, M8 record carries a source digest, M9 local outcome always failed, M10 trust ignores local verifier, M11 runtime composes escalation without cloud: all **KILLED**. M6 (window-routed job also calls `record_local`) **SURVIVED as equivalent**: `ClaudeCallLedger.record_local_outcome` already skips a window-routed job, so the driver guard is defence in depth and the observable result (no outcome row, covered by the window-trigger test) is identical.

### Important changes and reasons

- Local-first two-phase driver, because decision 248.1 forbids spending a Claude call before every candidate has a local verdict.
- Dedicated generation record and binding, because a correction `DisagreementBinding` needs a source digest that generation does not have (248.2).
- `resolve_review`, because without it a fully filled and consistent merge could never become ACCEPT (the merged recommendation is the stricter one). It is opt-in and cannot lift REJECT or hide an issue.
- Trust requires both verifiers, so a label cannot ride on a local Qwen report and Claude evidence without a label is refused.

### Problems, risks and remaining work

- **PM decision pending user review: window-trigger semantics under 248.1.** The window trigger is evaluated once per job after phase 1 (`window_route(job_id)` persists one routing per job). A window-routed job escalates at most one candidate (the top-ranked escalatable one) and records no local outcome; any other job records one outcome per job (`failed = any(candidate failed)`), not one per candidate. A failed window-routed call leaves the candidate unverified with the failure recorded. Alternative (per-candidate window outcomes) would skew the failure rate by `n`; not chosen.
- Pre-existing failures at INT `d2b3d0f7`, confirmed on an untouched export, not caused by this change: `tests/unit/test_auto_reference_reader_inventory.py` (13 tests, extra row `generation_pipeline.py submit _resolve`) and `tests/unit/test_verifier_select.py` (2 tests).
- Only one candidate is escalated per job. A second failing candidate stays unverified; this is the 248.1 reading ("top-ranked") and keeps the call count inside the cap.
- No live call was made. Claude behaviour is covered only by labelled doubles (`ScriptedClaude`).

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Cap, day share, API-error stop, window routing | `src/image_correction/claude_escalation.py`, `claude_call_ledger.py` at base `d2b3d0f7` | raw | One controller and ledger; `reserve_escalation` is a SQLite transaction; `record_local_outcome` skips window-routed jobs | source-verified |
| Per-check merge and disagreement records | `verification_merge.py` | raw | Stricter wins; SATISFIED vs VIOLATED recorded; recommendation = stricter | source-verified |
| Generation trust boundary | `generation_acceptance.judge_candidate`, `visual_verifier.py` | raw | Verdict binds candidate, request id, ledger, prompt and reference digests | source-verified |
| Attack classes | `tasks/R3_GEN_VERIFY_ESC_PREMORTEM_GEMINI.md` | raw | 29 rows, coverage below | assumption (author's analysis) |
| Decisions 245 and 248 | brief | summary | Points 1-5 as implemented above | documented |
| Haiku capability / reply shape | `configs/providers/claude-capabilities-20261008.json`, existing `test_claude_escalation.py` doubles | raw | Replies are doubled; no live call | documented, not live-tested |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Class |
|---|---|---|---|---|---|
| Generation verification escalation enabled | `claude.escalation.enabled` + `claude.escalation.roles.verification.enabled` | `ClaudeRoleSwitch` strict bool | off in `dev.yaml`, `linux-h200.yaml`, `r3-gen-8gb.example.yaml`; on in `overlays/claude-escalation.example.yaml` | `test_an_enabled_pipeline_loads_with_claude_verification_escalation`; `test_the_factory_composes_only_with_the_profile_role_and_reads_no_key` (off returns `None`); `test_escalation_switch_override_and_refusal` | configurable |
| Per-request trigger | `claude.escalation.triggers.per_request` | role switch | overlay | `test_all_candidates_verify_locally_then_one_claude_call_for_the_top_failing_one`; `test_without_a_trigger_for_this_job_the_local_result_stays` | configurable |
| Failure-rate window trigger | `claude.escalation.triggers.failure_rate_window.{enabled,window_jobs,failure_threshold,cooldown_jobs}` | strict ranges | overlay | `test_a_window_routed_job_escalates_with_the_window_trigger_and_adds_no_local_outcome`; `test_escalation_value_override_and_refusal` | configurable |
| Per-job cap (shared, atomic) | `claude.escalation.budget.max_calls_per_job` (1..3) | ceiling + `<= max_calls_per_day` | overlay | `test_the_three_call_job_cap_is_shared_with_the_other_roles`; `test_concurrent_jobs_reserve_the_last_day_slot_exactly_once`; `test_haiku_only_and_cross_field_refusals` | configurable (ceiling 3: safety-bound, decision 245) |
| Day share (shared with correction) | `claude.escalation.budget.max_calls_per_day` | ceiling | overlay | `test_the_day_share_is_shared_with_correction_jobs` | configurable |
| API-error stop | `claude.escalation.budget.max_api_errors` | ceiling | overlay | `test_api_error_stop` (ledger) | configurable |
| Model identity | `claude.escalation.model_id` | `Literal["claude-haiku-5-5"]` | all | `test_the_escalator_refuses_a_foreign_verifier_identity`; `test_haiku_only_and_cross_field_refusals` | artifact-bound |
| Disagreement record directory | `claude.escalation.disagreement_directory` | project-root containment | overlay | `test_the_generation_disagreement_record_binds_candidate_ledger_and_references`; `test_an_unwritable_disagreement_record_discards_the_merge` | configurable |
| Verification protocol needed | `verification.protocol` | `GENERATION_VERIFICATION_ESCALATION_PROTOCOL` refusal | `observation_first_v1` in all profiles | `test_generation_escalation_needs_the_observation_first_protocol_precisely` | protocol-bound |
| Cloud permission | `policy.allow_cloud` / submission | escalation composed only when `allow_cloud is True` | n/a | `test_without_cloud_permission_nothing_is_escalated`; `test_the_escalation_is_composed_only_for_a_job_that_allows_the_cloud` | safety-bound |
| Deadline | `generation_pipeline.deadlines.verification_seconds` and job deadline | existing ranges | existing | `test_a_verification_overrun_is_unverified_never_a_pass`; `deadline_monotonic` forwarded | configurable |
| Retained literals in the delta | evidence-id prefix `"claude-escalation."` + 40 hex; schema `claude-generation-verification-disagreement-v1`; error codes; label trigger/outcome allowlists | n/a | n/a | `test_the_label_validates_exactly_the_allowlisted_combinations`; record schema asserted | protocol-bound |

## Pre-mortem coverage (29 rows, `tasks/R3_GEN_VERIFY_ESC_PREMORTEM_GEMINI.md`)

New file = `test_generation_verification_escalation.py` (G); `test_claude_escalation.py` (E); `test_generation_acceptance.py` (A).

| Row | Class | Tracked test / reason |
|---|---|---|
| 1.1 | cross-candidate swap | G `test_an_escalated_report_is_bound_to_its_own_candidate_and_ledger`; A `test_reu01_report_of_another_candidate_index_is_refused`, `test_bind01_report_for_other_bytes_is_refused` |
| 1.2 | enhanced prompt substitution | G `test_a_multibyte_prompt_binds_identically_across_local_claude_and_verdict` (prompt digest bound from the ledger); A `test_report_for_another_ledger_is_refused` |
| 1.3 | reference tampering | G `test_an_escalated_report_is_bound_to_its_own_candidate_and_ledger` (references digest); A `test_f01b_identity_evidence_of_another_job_or_other_reference_bytes_is_refused` |
| 1.4 | planner identity spoof | G `test_planner_identity_cannot_diverge_between_the_local_and_the_claude_evidence` |
| 2.1 | negation misread | G `test_claude_never_adds_a_requirement_it_was_not_asked_about`; stricter-wins parametrization (G `test_the_stricter_verdict_wins_and_a_disagreement_is_recorded`). Claude's free-text evidence is not semantically checked: a schema-valid wrong SATISFIED on an UNVERIFIABLE check is accepted by design (decision 242); not pinned beyond the fill rule |
| 2.2 | count upgrade of local VIOLATED | G `test_a_locally_violated_candidate_is_never_escalated_so_claude_cannot_upgrade_it`, `test_the_merge_keeps_a_local_violation_whatever_claude_says` |
| 2.3 | hallucinated requirement id | G `test_claude_never_adds_a_requirement_it_was_not_asked_about`; A `test_report_with_an_invented_requirement_is_refused`, `test_report_missing_a_requirement_is_refused` |
| 3.1 | 3-call cap across roles | G `test_the_three_call_job_cap_is_shared_with_the_other_roles`; E ledger cap tests |
| 3.2 | day share | G `test_the_day_share_is_shared_with_correction_jobs` |
| 3.3 | crash holds the day share | not re-pinned here (ledger behaviour, unchanged): `test_claude_call_ledger.py::test_crash_after_dispatch_and_before_dispatch_remain_charged`; E in-flight rows hold both caps |
| 3.4 | API-error ceiling | not re-pinned (ledger, unchanged): E `test_api_error_stop` |
| 4.1 | concurrent last slot | G `test_concurrent_jobs_reserve_the_last_day_slot_exactly_once` |
| 4.2 | DINO vs verdict tier | A `test_dino_orders_inside_a_tier_only_and_never_across_verdicts`, `test_f05_dino_never_outranks_more_satisfied_fewer_unverifiable_or_more_identity`; G `test_the_ranking_summary_labels_the_escalation` |
| 4.3 | mixed best-of-n | G `test_all_candidates_verify_locally_then_one_claude_call_for_the_top_failing_one`; A `test_ranking_orders_by_tier_then_satisfied_then_unverifiable`, `test_automatic_selection_returns_the_best_ranked_verdict_itself` |
| 5.1 | no source digest | G `test_the_generation_disagreement_record_binds_candidate_ledger_and_references` (`source_sha256` absent) |
| 5.2 | record path traversal | E `test_escalation_value_override_and_refusal` (config containment, unchanged writer path via `ProjectPaths`); not re-pinned for the generation writer, which shares `_write_records` |
| 5.3 | record write failure | G `test_an_unwritable_disagreement_record_discards_the_merge` |
| 6.1 | verification stage overrun | existing `test_attempt2::test_a_verification_overrun_is_unverified_never_a_pass`; the escalation receives the same `deadline_monotonic`. No dedicated hanging-Claude test (reasoned, not pinned) |
| 6.2 | Claude refusal | G `test_a_failed_claude_verification_keeps_the_local_result` (parametrized: truncated, refusal, bad JSON) |
| 6.3 | malformed / truncated JSON | G same parametrized test |
| 6.4 | HTTP 429 | not re-pinned (ledger/client, unchanged): E `test_api_error_stop` and client error tests |
| 6.5 | network drop | not re-pinned: E `test_no_response_is_escalation_only_and_needs_dispatch` |
| 7.1 | cloud not allowed | G `test_without_cloud_permission_nothing_is_escalated`; `test_the_escalation_is_composed_only_for_a_job_that_allows_the_cloud` |
| 7.2 | automatic reference | G `test_automatic_references_block_the_escalation_and_the_candidate_stays_unverified`, `test_the_claude_verifier_itself_refuses_an_automatic_reference` |
| 7.3 | EXIF | G `test_claude_refuses_noncanonical_spatial_exif_before_any_dispatch` |
| 8.1 | multibyte prompt | G `test_a_multibyte_prompt_binds_identically_across_local_claude_and_verdict` |
| 8.2 | NFC vs NFD | `test_generation_verification.py::test_uni01_generation_restatement_is_nfc_equivalent_but_not_nfkc_folded`; the prompt digest comes from the ledger, never from Claude's echo (G multibyte test) |
| 8.3 | surrogate / NUL | `test_generation_pipeline.py::test_un02_a_nul_lone_surrogate_or_blank_prompt_is_refused` (admission, unchanged) |

## not_run

- Full suite (PM runs it at integration; CI is canonical). Windows CI (manual dispatch). Any live Claude call, GPU or network test.
- Mutant replays beyond the 11 listed; Hypothesis `explore` profile (the new label property ran under the default derandomized `ci` profile).
- `test_auto_reference_reader_inventory.py` and `test_verifier_select.py`: failing before this change (above).

## Handoff

- **Current status:** implementation, tests, ruff, mypy and mutants complete; changes unstaged in the worktree; scratch removed.
- **What was already done:** everything under "Work completed". Decisions 245 and 248 points 1-5 are pinned by tracked tests; the pre-mortem table is above.
- **What the next agent must do:** review (`opus-qa-high` plus Gemini) against the pre-mortem invariant; PM decides the window-trigger semantics note; PM commits, updates the README, `docs/`, `implementation-notes.md`, `tasks/LESSONS_LEARNED.md`, `tasks/STATUS.md` and `tasks/DECISIONS_INDEX.md` once at acceptance, and runs the full suite once at integration.
- **What must not be repeated:** do not re-run the full suite in the worktree; do not re-derive the pre-existing failures (confirmed on an untouched export); do not widen the hash-scope import closure; do not lift `resolve_review` into correction without a decision.


## Attempt 2 (fixes of both A1 reviews, PM-deduplicated list)

### Rulings and decisions

- **F1 (P2, blocking, class: a paid call or a window outcome reserved for a job that needs neither).** PM ruling on 248.1: when any candidate already passed locally, no candidate needs escalation, so the job makes no Claude call, spends nothing from the day share or the per-job cap, is never window-routed, and records one local outcome `failed=False`. `_escalate` returns before `window_route` in that case. The attempt-1 text above saying the window trigger is evaluated for every job after phase 1 is superseded by this.
- **PM decision pending user review: window-trigger semantics (unchanged).** One routing per job, at most one escalated candidate, no local outcome for a routed job. Reason: Opus confirmed it matches the correction side; per-candidate outcomes would skew the failure rate by `n`.
- **Residual (Opus N1, no code change).** The final record `request_id` points to the local evidence; Claude's evidence id appears only in the label. Revisit only if a consumer needs the Claude id as the primary key.

### Fixes

| Finding | Change | Test |
|---|---|---|
| F1 | `_escalate` (`generation_acceptance.py`): a local pass records `failed=False` and returns before routing; the target must also pass the new `_fill_can_lift` (no `NOT_COMPLETED`, no job cap, no settled identity shortfall); with no target, no request or a blocked automatic reference the local result is recorded as `failed=any(attempted)` and the job is not routed | `test_a_local_pass_means_no_candidate_needs_claude` (pass index 0 and 1, per-request and window), `test_a_candidate_no_fill_can_lift_is_not_escalated` (cap, no judge, unconfirmed identity, both triggers) |
| F2 | test only | `test_a_job_with_no_liftable_candidate_records_one_failed_outcome_when_any_failed` (one failed and one unclear candidate: one `failed=1` outcome) |
| F3 | `merge_verification_payloads` docstring states the stricter rule the code applies (NOT_APPLICABLE and REJECT keep the stricter recommendation) | `test_property_resolve_review_never_lifts_a_rejection_or_an_open_item` (Hypothesis over real observation payloads plus clean REVIEW, REVIEW-with-uncertainty and clean REJECT variants) |
| Expectation | the healthy composed job records `["record_local:False"]` and is not routed | `test_generation_pipeline_runtime.py` |

### Sibling sweep (F1 class)

- Window-routed jobs: a job with a local pass is never routed (tested with a window pre-filled to trip); a job whose candidates are all unliftable is not routed either.
- Cap-reached path: a candidate with `cap_reasons` is not a target; the job records its local failure and no reservation is held (ledger counts unchanged).
- Automatic-reference block: decided before `window_route`; the local result counts and the candidate carries `blocked_automatic_reference`.
- Selection order: `rank_candidates` is unchanged. A passed candidate outranks every other tier and no escalation runs when one exists, so an escalated result never displaces a local pass.
- Outcome count: one outcome per job on every non-routed path; a routed job records none (unchanged).

### Checks (attempt 2)

- `ruff check src tests`: `All checks passed!`. `ruff format --check src tests`: `694 files already formatted`. `mypy src`: `Success: no issues found in 252 source files`.
- Affected tests (`-n 2`, slot limiter), 12 files (escalation, runtime, acceptance, acceptance config, pipeline config, verification, `test_claude_escalation`, `test_auto_reference_off_golden`, `test_evidence_hash_scopes` (unchanged), `test_json_depth`, `test_r3_gen_8gb_profile`, `test_wp12_service_profiles`): 906 passed. After the last property-pool edit the escalation and verification files were rerun: 88 passed.
- Mutants (copied tree, focused file `test_generation_verification_escalation.py`): 10 run, 10 killed in the final state.

| Mutant | Result |
|---|---|
| RM-A `any(attempted)` -> `all(attempted)` | killed (F2 test) |
| RM-C remove `and not uncertainties` | survived at first (the pool held no clean REVIEW with an uncertainty); pool extended and clean payloads drawn directly; killed |
| RM-D drop `recommendation is REVIEW` (would lift REJECT) | survived at first (no clean REJECT in the pool); clean REJECT variant added; killed |
| G1 drop the local-pass early return | killed |
| G2 pass outcome `failed=True` | killed |
| G3, G4, G5, G7 drop `cap_reasons`, `identity_failure`, identity mismatch, `NOT_COMPLETED` from `_fill_can_lift` | each killed |
| G6 drop the blocked-reference skip | killed |

### Configuration audit (attempt 2)

No new or changed setting, schema, profile or literal. `_fill_can_lift` reads existing verdict fields only; the attempt-1 audit still holds.

### not_run

- Full suite (CI is canonical); Hypothesis `explore` profile; Windows CI; any live Claude, GPU or network call.

### Handoff (attempt 2)

- **Current status:** F1, F2, F3 fixed and N1 recorded; tests, ruff, mypy and mutants done; changes unstaged; scratch removed.
- **What was already done:** this section and the attempt-1 report above.
- **What the next agent must do:** delta re-review of `_escalate`, `_fill_can_lift`, the merge docstring and the new tests; the PM commits and updates the docs, `implementation-notes.md`, `tasks/LESSONS_LEARNED.md`, `tasks/STATUS.md` and `tasks/DECISIONS_INDEX.md` once at acceptance.
- **What must not be repeated:** the full suite in the worktree; the attempt-1 mutant list; widening the hash-scope import closure.

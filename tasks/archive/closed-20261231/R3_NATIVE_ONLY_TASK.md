> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-NATIVE-ONLY a1: Qwen and FLUX.2 Klein routes use `native_only`

## Task brief

- **Task name:** R3-NATIVE-ONLY attempt 1 (R-024, R-025, R-172).
- **Responsible role:** Developer (preservation strategy, evidence binding; high-risk).
- **Task difficulty and assigned model:** hard/high-risk; Claude Code, Sonnet 5.5 (`sonnet-implementer-high`), decision 213.
- **Reasoning effort and reason:** agent default; no effort override was set by the PM.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Objective:** Qwen-Image-2.1 and FLUX.2 Klein routes run `native_only` with outside-support drift in `report` mode; SDXL keeps `deterministic_composite`; mixed strategies are admitted in one ordered chain; composite stays selectable per route.
- **Current status:** a1 implemented, tested and committed on `r3-native-only-20261009` (no push); reviewed; a2 (below) fixes the PM triage list.
- **What was already done:** see Completion report.
- **Scope and affected files:** `src/image_correction/config.py`; `configs/dev.yaml`, `configs/external-vllm-omni-flux2-klein.example.yaml`, `configs/external-vllm-omni-flux2-klein-9b.example.yaml`, `configs/external-sglang-qwen-image-2-1.example.yaml`, `configs/README.md`; tests listed below; `docs/editors.md`, `docs/note/N067`, `docs/note/N068`, `implementation-notes.md`.
- **Acceptance criteria:** the brief's hazards 1-6, the allowlist invariant, one tracked test per attack class, a Hypothesis property, 3-10 mutants, digest list.
- **Constraints:** brief footer (decision 183); no PM-owned file edited; no full suite.
- **What must not be repeated:** the full-tree sweep (it stalls on pre-existing slow tests, see Problems).

### Research required before code

Read `tasks/R2_D6_COMPOSITE_RULES_TASK.md` and decisions 114, 153a, 154, 156, 203a; confirm in code that the runtime is already route-local.

### Configuration impact

Per-route `correction.preservation.<route>.strategy` (Qwen, FLUX: `native_only`; SDXL unchanged) in `configs/dev.yaml` and the two vLLM-Omni and one SGLang example; per-route `correction.technical_verification.<route>.outside_support_mode` (`report` for Qwen and FLUX); the mixed-chain admission rule in `CorrectionSettings.validate_preservation_routes` (refusal removed). Schema: `CorrectionPreservationSettings`, `CorrectionTechnicalVerificationSettings`, `CorrectionSettings` in `src/image_correction/config.py`. Not changed: `configs/linux-h200.yaml` (already `native_only`), the R1 examples (native_only, `off` kept as recorded), `services/correction.example.yaml` (composite).

## Completion report

- **Work completed:**
  - `config.py`: removed the decision-114 chain-uniformity refusal (R-025). Admission is decided per route.
  - `dev.yaml` and the three examples: Qwen and FLUX `native_only` (four composite keys null, `mask_dilation_px` 0, `max_resolution` null) with `outside_support_mode: report`; SDXL unchanged.
  - Runtime needed no change: `candidate_routes_from_runtime`, `_may_advance`, `review_candidate`, `_has_automatic_composite_evidence`, `verify_raw_candidate` and the pipeline composite gates are already route-local (see Research evidence); the new tests pin that.
- **Result and evidence:** `tests/unit/test_native_only_routes.py` (31 tests, new) plus the updated tests below pass; 9 of 9 mutants killed.
- **Important changes and reasons:** one validation rule lifted, profiles flipped, tests added or adapted, docs aligned.
- **Problems, risks and remaining work:**
  1. **Residual (needs a PM decision).** A `pixel_exact` request on a native route that lacks `supports_pixel_exact` ends at terminal stage SUPPORT (`pixel_exact_unsupported`, `UNSUPPORTED`). `_may_advance` admits only PREFLIGHT, so the job pauses `NEEDS_REVIEW` / `candidate_outcome_not_retry_safe` at the first native route and never reaches the composite SDXL route in the dev chain. Fail-closed, tested in `test_native_pixel_exact_request_is_refused_before_the_editor_at_the_support_stage` and `test_pixel_exact_request_pauses_at_a_native_route_instead_of_reaching_the_composite`. Options: admit the SUPPORT-stage `pixel_exact_unsupported` result in `_may_advance`, or order the composite route first. I changed neither. **Superseded by a2 (F1): per-route eligibility skip.**
  2. In AUTOMATIC review mode a passing native candidate completes without a composite proof (pre-existing native behaviour). With `report` its drift is recorded, not gated; the visual verifier still runs. Unmeasurable drift (missing mask) stays `NEEDS_REVIEW`, an invalid mask `FAILED`, even in `report` (tested).
  3. The WP8 evaluation harness (`wp8_evaluation.py:992`) freezes a 0-px, 0-feather deterministic-composite baseline and refuses a native route. `tests/unit/test_wp8_evaluation.py` derives its single-route profiles from `dev.yaml`; its `single_route` helper now selects the composite strategy explicitly. Any hand-derived `configs/evaluation/wp8-*.local.yaml` must do the same.
  4. Pre-existing failures and slow tests (unchanged by this diff): see Problems table below.
  5. Hash scopes: `config.py` is in the import closure of the top evidence-hash scopes (`test_top_scope_equals_full_project_import_closure`), so qualification evidence bound to those scopes needs PM requalification. I did not enumerate every scope.
  6. The decision 203a row was not readable in the worktree copy of `tasks/DECISIONS_INDEX.md`; it is cited through R-172 in `tasks/REQUIREMENTS.md`.

### Fail-closed invariant (allowlist)

A correction chain is admitted only if, for each ordered route `r`, all of the following hold, independently of the other routes:

1. `r` has exactly one `preservation` entry and one `technical_verification` entry (route sets equal, no extras).
2. `preservation[r].strategy` is exactly `native_only` or `deterministic_composite`.
3. `native_only`: `inner_feather_px`, `png_compress_level`, `max_feather_pixel_passes` and `candidate_color_metadata` are all null; `mask_dilation_px` and `max_resolution` are at their defaults.
4. `deterministic_composite`: all four composite keys are present and valid; the feather work bound holds.
5. `technical_verification[r].outside_support_mode` is exactly `off` or `report` (`gate` and anything else refused until the 184 calibration), for both strategies.

At run time the candidate's strategy is the strategy of the route that produced it (`CandidateRoute.preservation_strategy`); a stored candidate is accepted for review only under a route whose strategy equals the stored summary's strategy, and only a composite route AND a composite result ever form composite evidence.

### Attack classes and tracked tests (`tests/unit/test_native_only_routes.py`, `test_config_preservation.py`)

| Class | Test |
|---|---|
| Profile shape (R-024, R-172) | `test_tracked_profiles_use_the_r172_strategy_and_drift_mode`, `test_dev_chain_mixes_strategies_in_the_configured_order` |
| Mixed-chain admission, any order (R-025) | `test_property_chain_admission_is_per_route_and_order_independent` (Hypothesis), `test_ordered_routes_may_mix_preservation_strategies` |
| One bad route poisons only an invalid chain, in any position | `test_property_a_single_route_defect_is_refused_in_any_chain` (Hypothesis, `DEFECTS` table) |
| Strategy spelling or unknown value | `test_property_strategy_outside_the_allowlist_is_refused` (Hypothesis) |
| `outside_support_mode` allowlist, both strategies | `test_outside_support_mode_allowlist_is_independent_of_the_strategy` |
| Missing or extra route entries | `test_every_ordered_route_still_needs_its_own_preservation_entry` |
| Override isolation | `test_non_default_route_overrides_reach_only_that_route`, `test_a_composite_route_can_be_switched_to_native_only_alone`, `test_a_route_can_be_switched_back_to_native_only_by_configuration` |
| Report mode never gates; unmeasurable stays fail-closed | `test_native_route_drift_mode_controls_only_the_leakage_outcome`, three `verify_raw_candidate` tests (missing mask, invalid mask, ratio recorded) |
| Native never reaches the composite verifier or pipeline | same drift test (monkeypatched composite entry points fail if reached), `test_a_native_route_cannot_be_completed_with_composite_evidence` |
| Binding across a mixed chain | `test_native_rejection_advances_to_a_composite_route_with_its_own_bindings`, `test_composite_precall_refusal_advances_to_a_native_route_without_composite_proof`, `test_review_binds_the_stored_strategy_of_each_chain_position`, `test_a_stored_native_candidate_cannot_be_accepted_under_a_composite_route` |
| pixel_exact on a native route | two tests named in Problems item 1 |

Updated existing tests: `test_config_preservation.py` (refusal replaced; profile tables), `test_editor_route_profiles.py`, `test_wp12_b2c_settings.py`, `test_openai_images_correction_route.py` (composite selected explicitly where the test needs it), `test_wp8_evaluation.py` (helper), `test_auto_reference_off_golden.py` (digests).

### Digests and goldens that change

| Pin (`tests/unit/test_auto_reference_off_golden.py`) | Old `runtime_config_sha256` | New |
|---|---|---|
| `configs/dev.yaml` | `ea1f5a81...9060` | `804f09ae5004407f0b74000a20822659b05a582070c5971bf51a3f41ad455b14` |
| `external-vllm-omni-flux2-klein-9b.example.yaml` | `25233b1d...1dd3` | `d6bcea48378d56a5ed1f820e2a020e1ea80daff54304be86ea3249af80e98e8b` |
| `external-vllm-omni-flux2-klein.example.yaml` | `3d46a3de...62fe` | `c46bfd78b3e40eebf120c9837f725f4fca1010dbe688ec005870a442c6f8943d` |

No historical `runs/` evidence was touched. The SGLang example changed too but refuses validation since P3 (pre-existing), so it has no pin.

### Research evidence

| Question | Source (file plus version, commit) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Does the mixed-strategy rule survive, and is native acceptance changed? | `tasks/R2_D6_COMPOSITE_RULES_TASK.md` lines 58-87 (worktree HEAD `50979e3`) | raw | The one-strategy-per-chain rule was a config guard; native acceptance is unchanged | source-verified |
| What do decisions 114, 153a, 154, 156 say? | `tasks/DECISIONS_INDEX.md` (worktree) | raw | 114 introduced the chain-uniformity refusal; 156 allows mixed chains (R-025). 203a row not in the worktree copy | source-verified |
| User requirements | `tasks/REQUIREMENTS.md` R-024, R-025, R-034, R-172, R-182 (PM input copy) | raw | as quoted in the brief | documented |
| Is runtime route-local? | `candidate_coordinator.py` (`candidate_routes_from_runtime`, `_may_advance`, `review_candidate`, `_has_automatic_composite_evidence`, `verify_stored_composite`), `technical_verifier.py` (`verify_raw_candidate`), `correction_pipeline.py` (`_verify_composite_final`), `config.py` (`validate_strategy_settings`, `validate_preservation_routes`, `outside_support_mode`) at HEAD `50979e3` | raw | Strategy is read per route; native record has no composite; composite verification rejects non-composite; `gate` refused without calibration | source-verified |
| Verifier report-mode behaviour | `technical_verifier.py` `verify_raw_candidate` | raw | `report` records the ratio and sets the check NOT_APPLICABLE; missing mask UNVERIFIABLE (NEEDS_REVIEW); invalid mask FAILED | source-verified, then pinned by tests |
| Prior analysis | `docs/note/N066`, `N067`, `N068` | summary | N068 S5 (chain refusal) lifted; N067 4.1 updated | documented |
| External libraries | none used beyond Hypothesis and pytest already pinned | n/a | no external API relied on | n/a |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Qwen route strategy | `correction.preservation.qwen-image-images-edit.strategy` | `CorrectionPreservationSettings.validate_strategy_settings` (allowlist, native keys null) | `dev.yaml` native_only; H200 native_only | allowlist property, `test_non_default_route_overrides_reach_only_that_route` | configurable |
| FLUX route strategy | `correction.preservation.flux2-klein-images-edit.strategy` (and the two `vllm-omni-flux2-klein*` route ids in the examples) | same | `dev.yaml`, two vLLM-Omni examples | same, plus `test_a_composite_route_can_be_switched_to_native_only_alone` | configurable |
| SDXL route strategy | `correction.preservation.sdxl-images-edit.strategy` | same, composite keys required | `dev.yaml` composite (feather 0, compress 6, passes 2^30, `untagged`) | `test_a_route_can_be_switched_back_to_native_only_by_configuration` | configurable |
| Composite keys on native | `inner_feather_px`, `png_compress_level`, `max_feather_pixel_passes`, `candidate_color_metadata` | must be null under native_only | all native entries null | defect table in the Hypothesis property | configurable (null) |
| Native `mask_dilation_px`, `max_resolution` | same entry | default only under native_only | `0`, null | `test_reference_cap_and_composite_max_resolution_are_exclusive` | configurable |
| Outside-support drift mode | `correction.technical_verification.<route>.outside_support_mode` | Literal `off`/`report`/`gate`; `gate` refused | `report` for Qwen/FLUX in dev and examples; SDXL `off`; R1 examples keep `off` | `test_outside_support_mode_allowlist_is_independent_of_the_strategy`, drift-mode test | configurable |
| Drift ratio threshold | `max_outside_support_change_ratio: 0.02` | existing validation, unchanged | unchanged in profiles | gate only, still refused | configurable (unchanged) |
| Mixed-chain admission | `correction.candidate_policy.ordered_service_ids` x `preservation` | per-route; chain refusal removed | `dev.yaml` chain [qwen, flux, sdxl] | chain property, `test_ordered_routes_may_mix_preservation_strategies` | configurable |
| Per-candidate strategy binding | derived (`CandidateRoute.preservation_strategy`) | not a setting | n/a | binding tests in the table above | safety-bound |
| Allowlist literals `native_only`, `deterministic_composite`, `off`, `report`, `gate` | schema `Literal` types | pydantic Literal | n/a | spelling property | protocol-bound |
| Test literals (route ids, 512 px sizes, Hypothesis example counts) | tests only | n/a | n/a | n/a | test-only |

No retained literal is a defect. No new source literal was added.

### Checks

| Check | Result |
|---|---|
| `tests/unit/test_native_only_routes.py` | 31 passed |
| golden, b2c, openai route, route profiles, config_preservation | 186 passed together |
| Affected set A (35 files, `-n 2`) | 1430 passed, 38 skipped, 14 failed: 6 pre-existing on HEAD (`test_wp12_service_boundary` editor-serve inbound key, `test_private_flux_evaluation` x2, `test_qwen_prompt_preflight` x2, `test_cli` doctor); 8 caused by this change, all fixed (3 digest pins, b2c x1, openai route x3, route profiles x1) |
| Affected set B (per-file, `-n 0`) | passed except the rows in Problems |
| `test_wp8_evaluation.py` | 52 failed before the helper fix, 84 passed after |
| `ruff check` (changed `.py`) | `All checks passed!` |
| `ruff format --check` (7 changed `.py` files, run before the WP8 helper edit; the edited file was then formatted with `ruff format` and reported `1 file left unchanged`) | `7 files already formatted` |
| `mypy src/image_correction/config.py` | `Success: no issues found in 1 source file` |
| LF endings on all changed files | no CR bytes |

### Problems table (slow or failing tests; not caused by this diff)

| File | Observation | Base check |
|---|---|---|
| `test_a3_synthesized_placement.py` | exceeds 420 s with `-n 0`; the 7th test, `test_parent_bound_dispatch_rechecks_every_parent_state[stale_rights]`, hangs or loops | reproduced on a complete `git archive` of HEAD (`base-full`). This is the test that kept one xdist worker at 100 % CPU in the stopped sweep |
| `test_auto_reference_authority.py` | timed out at 420 s | also times out on `base-full` |
| `test_auto_reference_use_guard.py` | timed out at 420 s (passing dots only, then stalls) | also times out on `base-full` |
| `test_auto_reference_a8_storage.py` | 2 failed | 2 failed on `base-full` |
| `test_b3_tls_qualifier.py` | 9 failed ("recorded with other listener settings" and CA-set tests) | 9 failed on `base-full` |
| `test_support_preview_attempt2.py::test_all_query_and_response_identity_fields_remain_bound` | 1 failed | fails identically on base |
| slow but passing | `_execution` 105 s, `_revocation` 300 s, `_one_door` 322 s, `test_candidate_coordinator` 61 s | n/a |

### Mutants (copied tree, focused tests, `-n 2`; all killed)

| Id | Mutation | Killed by |
|---|---|---|
| M1 | re-add the one-strategy-per-chain refusal | 61 tests |
| M2 | native colour check weakened (`composite_values[:3]`) | defect property |
| M3 | `gate` refusal disabled | allowlist test |
| M4 | `candidate_routes_from_runtime` takes the first route's strategy | dev-chain test, chain property |
| M5 | `_has_automatic_composite_evidence` ignores the route strategy | `test_a_native_route_cannot_be_completed_with_composite_evidence` |
| M6 | `review_candidate` drops the route-strategy compare | two review-binding tests |
| M7 | verifier `report` branch disabled | two verifier tests |
| M8 | one dev `report` changed to `off` | profile table test |
| M9 | pipeline forces `composite_route = True` | 7 tests |

### `not_run`

- Full suite (Ubuntu CI is canonical).
- Live, GPU and endpoint tests (none in scope).
- Three files that time out at 420 s on the unchanged base too, so their result cannot be compared: `test_a3_synthesized_placement.py`, `test_auto_reference_authority.py`, `test_auto_reference_use_guard.py`.
- The SGLang Qwen example end-to-end load (refuses validation since P3).
- Re-qualification of hash-scoped evidence (PM).

## Handoff

- **Current status:** implementation, tests, mutants and docs complete; committed on `r3-native-only-20261009` in the worktree (no push). Awaiting review.
- **What was already done:** see Completion report, Checks and Mutants.
- **What the next agent must do:** (1) PM decision on Problems item 1 (SUPPORT-stage `pixel_exact_unsupported` advance versus route order); (2) review for the class sweep; (3) triage the pre-existing slow and failing tests separately (a3 loop first); (4) requalify hash-scoped evidence; (5) add the decision 203a provenance row if missing.
- **What must not be repeated:** the broad sweep; re-deriving the mixed-chain refusal analysis; rewriting `runs/` evidence.

## a2: PM triage fixes (Sonnet attempt 2 of 2, decision 213)

Inputs: `tasks/R3_NATIVE_ONLY_A1_REVIEW_CLAUDE.md`, `tasks/R3_NATIVE_ONLY_A1_REVIEW_GEMINI.md` ("PM triage" binding). Requirements: R-024, R-025, R-034, R-172, R-182, R3-AUTO-MODE (decisions 212/215).

- **Current status:** all nine triage items implemented; tests, 10 mutants (all killed), format, lint and mypy done; not committed.
- **What was already done:** see the fix table, Checks and Mutants below.
- **What the next agent must do:** (1) review only the a2 delta (coordinator skip, operator authorization, `_may_advance` SUPPORT branch, shared eligibility function, the new tests); (2) PM requalifies evidence bound to the hash scopes below; (3) triage the pre-existing failures listed under Problems; (4) add the decision 203a provenance row if missing.
- **What must not be repeated:** the broad sweep; re-deriving the mixed-chain analysis; running the a3 fixtures; adding a NEEDS_REVIEW or authorization rest on the automatic path.

### Stated invariant (F1, allowlist)

A route `r` is **eligible** for a job iff `route_ineligibility(strategy(r), supports_pixel_exact(r), job.effective_preservation_mode, global_edit)` is `None`, where:

- `semantic` (or an unknown mode `None`) -> eligible (an unknown mode never skips; the `_may_advance` backstop decides);
- `pixel_exact` -> eligible iff the route advertises `supports_pixel_exact`, or it is `deterministic_composite` and the edit has no global region;
- any other mode string -> `ValueError` (fail closed).

Consequences, all through the one function in `deterministic_composite.py`: the SUPPORT preflight refuses an ineligible route with `pixel_exact_unsupported`; the coordinator **skips** an ineligible route before the authorization check (zero editor calls, a `route_ineligibility` summary, reason `candidate_route_unsupported`); the first eligible route from the cursor is the one the operator authorizes and the coordinator runs; if none is eligible the job ends `FAILED` / `candidate_route_unsupported` (WP8 maps it to `UNSUPPORTED`), never `NEEDS_REVIEW`. Skips are recomputed from the durable facts on every pass and are bound in the skip summary; no stored record can forge or suppress one.

### Fix table

| # | Item | Fix | Tracked test (`tests/unit/test_native_only_routes.py` unless noted) |
|---|---|---|---|
| F1 | P2 chain stop on SUPPORT-stage refusal | shared `route_ineligibility` / `first_eligible_route_index`; `CandidateRoute(.Callbacks).supports_pixel_exact` (strict bool, from `capabilities.supports_pixel_exact` in `correction_production.py`); coordinator skip in `_run_admitted`; `first_eligible_route_index`; operator `_require_first_eligible_route` (register and fork) ends the job FAILED when none is eligible; `require_current_route_authorization` uses the first eligible route; `_may_advance` SUPPORT branch only when `editor_result is None`, codes within `ROUTE_ELIGIBILITY_REFUSALS`, durable mode `pixel_exact` and a non-certified route | `test_route_ineligibility_matches_the_allowlist` (16), `..._leaves_an_unknown_mode_to_the_backstop_and_rejects_garbage`, `test_support_stage_refusal_follows_the_shared_eligibility_rule` (4), `test_route_capability_carries_the_advertised_pixel_exact_fact`, `test_pixel_exact_on_the_dev_chain_skips_native_routes_and_reaches_the_composite` (review and automatic; zero Qwen/FLUX calls), `test_global_pixel_exact_edit_skips_a_composite_route_for_a_certified_native_one`, `test_a_chain_with_no_eligible_route_ends_unsupported_and_never_parks` (8), `test_a_semantic_request_never_skips_an_eligible_native_route`, `test_a_job_without_a_durable_mode_takes_the_mode_from_its_stored_plan`, `test_ineligible_routes_after_a_rejected_candidate_still_exhaust_to_review`, `test_may_advance_admits_only_the_route_fact_support_refusal`, the operator tests (first eligible route, none eligible ends FAILED, placement window), `test_property_operator_route_equals_the_coordinator_first_eligible_route` (Hypothesis, real store and coordinator). The two old pause tests are replaced |
| N1 | P3 automatic mode never completes a composite route on a native-labelled result | test only (code already route-local) | `test_automatic_mode_never_completes_a_composite_route_on_a_native_labelled_result` |
| G1 | Gemini P3 drift failure paths in report mode | four tests: NaN threshold raises `ValidationError`; empty (zero-area) support mask FAILED; mismatched canvas FAILED; full-canvas support records zero drift | four `verify_raw_candidate` report-mode tests |
| G2 | Gemini P3 qwen-image comment | R-172 comment above `outside_support_mode: report` in `configs/dev.yaml` (digest pin unchanged) | `test_tracked_profiles_use_the_r172_strategy_and_drift_mode` |
| H1 | Haiku item 1: audit rows for the SGLang example, contradictory status line | one audit row per value (below); status line corrected (line 11) | `test_sglang_example_route_blocks_validate_and_refuse_defects` |
| N2 | Hypothesis properties honour `--hypothesis-profile=explore` | removed the three `@hypothesis_settings(max_examples=40)` pins | `-k property --hypothesis-profile=explore`: 4 passed in 455 s |
| N3 | `configs/README.md` statement on automatic mode | now matches `validate_correction_composition` (automatic refused only for non-production routes); composite routes are allowed | n/a (doc); `docs/editors.md:636` aligned |
| N4 | R1 examples keep `off` | nothing requires `off` for FLUX (no recorded-evidence pin reads it); switched `flux2-klein-images-edit` / `flux2-klein` to `report` with a comment; `sdxl` and `gemini-c06` keep `off`; pins re-pinned | `PROFILE_TABLE` rows, `test_auto_reference_off_golden.py` |
| R1 | Residue | a1 scratch removed | n/a |

### Sibling sweep: every SUPPORT-stage refusal in `support_assembly.py` (current lines)

| Reason | Line | Class | Disposition |
|---|---|---|---|
| `pixel_exact_unsupported` | 713 | eligibility-decidable from (strategy, capability, mode, scope) | shared function; chain skips it |
| `editor_capabilities_unavailable` | 661 | environment fault, identical for any request | fail closed (UNSUPPORTED); not a route-eligibility fact |
| `mask_transport_unavailable` | 699 | unreachable (`MaskTransport` has three allowed values) | none |
| `envelope_transform_unqualified` 685, `placement_support_dilation_forbidden` 751, `relation_envelope_transform_unqualified` 1135 | strategy dilation x plan evidence, not mode/scope | residual: pauses as before (fail-closed, not a new rest) |
| `references_unsupported` 1494, `reference_limit_exceeded` 1498, `reference_role_unsupported` 1524 (`reference_rights_rejected` 1520) | capability x request reference assets | residual: needs request assets, not decidable from the durable facts here |
| `layout_change_not_permitted` 679/963, `global_edit_not_permitted` 726/762, `placement_not_permitted` 739/746, `sam_query_limit_exceeded` 768, `plural_candidate_limit_exceeded` 885, `sam_resource_limited` 897, `relation_envelope_*` 1101-1156 | job-level, route-independent | a skip cannot help; unchanged |
| NEEDS_REVIEW-class reasons | n/a | route-independent evidence pauses | unchanged |

Only the first class is route-dependent in a way the durable facts decide, so only it is skipped. The residual route-dependent refusals keep the a1 behaviour (the job stops at that route; the `_may_advance` backstop admits nothing outside `ROUTE_ELIGIBILITY_REFUSALS`).

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Which SUPPORT refusals depend on the route? | `support_assembly.py` `_preflight` and callers (worktree HEAD `f2c2c11`) | raw | table above | source-verified |
| Which transitions may the coordinator use for a skip? | `correction_jobs.py` state machine | raw | RUNNING -> QUEUED/FAILED/NEEDS_REVIEW allowed; QUEUED -> QUEUED not, so a skip passes through RUNNING | source-verified |
| How does `FAILED candidate_route_unsupported` surface? | WP8 mapping `("failed","candidate_route_unsupported") -> UNSUPPORTED` | raw | no new status needed | source-verified |
| Is the global flag and request mode durable? | stored route authorization payload, `job.effective_preservation_mode` | raw | the mode can be `None` for a legacy job; the stored plan carries both | source-verified, then tests |
| Hypothesis profiles | `tests/conftest.py` `ci` vs `explore` | raw | `ci` derandomized; `explore` 2000 examples; per-test `max_examples` pins override both | source-verified |
| User requirements | `.tmp/pm-input/REQUIREMENTS.md` R-024, R-025, R-034, R-172, R-182 | raw | as in the brief | documented |
| External libraries | none new | n/a | n/a | n/a |

### Configuration audit (a2)

The a2 runtime path adds no deployment setting; it derives facts from existing configuration and the advertised capability.

| Value | Config path / source | Validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Route pixel-exact certification | derived from `capabilities.supports_pixel_exact` (not a setting) | strict `bool` in `CandidateRoute` / `CandidateRouteCallbacks` (TypeError) | all routes | `test_route_capability_carries_the_advertised_pixel_exact_fact`, certified-route cases | safety-bound |
| Effective preservation mode | `request.policy.preservation_mode` (stored as `job.effective_preservation_mode`) | `Literal` in `CorrectionPolicy`; unknown string raises | n/a (request field) | mode cases in the allowlist and stored-plan tests | protocol-bound |
| Global-edit fact | stored reviewed plan regions | read from the route authorization payload; unreadable -> no skip, backstop applies | n/a | global, unreadable-plan and property tests | safety-bound |
| Reason codes `pixel_exact_unsupported`, `candidate_route_unsupported`; summary key `route_ineligibility` | wire constants | closed set `ROUTE_ELIGIBILITY_REFUSALS` | n/a | `test_may_advance_admits_only_the_route_fact_support_refusal` | protocol-bound |
| Candidate window | `correction.candidate_policy.max_edit_rounds` (unchanged); placement jobs use one route | `RuntimeSettings` | `dev.yaml` | operator placement-window test | configurable (unchanged) |
| SGLang `strategy` | `correction.preservation.sglang-qwen-image-2-1.strategy` | `CorrectionPreservationSettings` allowlist | `external-sglang-qwen-image-2-1.example.yaml:600` `native_only` | block test above | configurable |
| SGLang `inner_feather_px` | same entry | null required under `native_only` | `:601` null | block test (`inner_feather_px: 0` refused) | configurable |
| SGLang `png_compress_level` | same entry | null required | `:602` null | defect table property | configurable |
| SGLang `max_feather_pixel_passes` | same entry | null required | `:603` null | defect table property | configurable |
| SGLang `candidate_color_metadata` | same entry | null required | `:604` null | defect table property | configurable |
| SGLang `mask_dilation_px` | same entry | default 0 only | `:607` 0 | block test (`1` refused) | configurable |
| SGLang `max_resolution` | same entry | null only | `:608` null | block test (`1024` refused) | configurable |
| SGLang `outside_support_mode` | `correction.technical_verification.sglang-qwen-image-2-1.outside_support_mode` | `off`/`report` only | `:586` `report` | block test (`gate` refused) | configurable |
| SGLang route-set equality | `ordered_service_ids` vs `preservation` and `technical_verification` | per-route entries required | the single route | `test_every_ordered_route_still_needs_its_own_preservation_entry` | configurable |
| R1 FLUX drift mode | `correction.technical_verification.{flux2-klein-images-edit,flux2-klein}.outside_support_mode` | as above | private-flux and c06 examples: `report` | `PROFILE_TABLE` rows | configurable |
| R1 SDXL and Gemini drift mode | same path for `sdxl`, `gemini-c06` | as above | `off` (composite and Gemini keep it) | `PROFILE_TABLE` rows | configurable |

The full SGLang example still refuses to load for an unrelated, pre-existing error ("Qwen Images Edit route requires its explicit prompt contract" at `editor.openai_images`), so its route blocks are validated directly on their schemas; this is not an end-to-end load. No retained literal is a defect.

### Digests and hash scopes that change

| Item | New value |
|---|---|
| `r1-c06-three-route-evaluation.example.yaml` `runtime_config_sha256` (old `9c6a956f...`) | `044d885b3abaf358fb7a6d4e9467b1a33b7cb120b5464ae4381941efb5b9ebff` |
| `r1-private-flux-evaluation.example.yaml` `runtime_config_sha256` (old `7fb75750...`) | `7f356847ab3a0acceb8692b0928d5a7f4c2975de32acd7b81fdc4fedcdb54a06` |
| `configs/dev.yaml` | comment only; `runtime_config_sha256` pin unchanged |

Changed source files (sha256) and the hash scopes that contain each of them (`capacity-one`, `flux-http`, `gemini-reference`, `qwen-http`, `served`; PM requalifies bound evidence):

| File | sha256 |
|---|---|
| `src/image_correction/candidate_coordinator.py` | `68ee3a38040d0b54c0680cbeb7b008f947db27ad98de54028ea66785a6d95f4f` |
| `src/image_correction/correction_production.py` | `da5b849d2f90299aa348e642b9f2d08403a3e20ce43f2695fb1f6cbd263a7a66` |
| `src/image_correction/correction_review_operator.py` | `1314c6d40b055509f9f22baa74bb0b2f43fa67d9a074cd15e1b1a3ef42f6db02` |
| `src/image_correction/deterministic_composite.py` | `64316a41a103b543d57c8580ba3753203915d764fc4d47c02592eea978f9b10c` |
| `src/image_correction/support_assembly.py` | `84b86c35f2695c601ce0d654eab6830dc33cadd0ddc9abce08af3a3a1d74601e` |

### Checks (a2)

| Check | Result |
|---|---|
| `tests/unit/test_native_only_routes.py` | 88 tests; all pass |
| `-k property --hypothesis-profile=explore` (4 properties) | `4 passed, 80 deselected in 455.40s` |
| Affected set (33 files via the slot limiter, `-n 2`, no full suite) | `1 failed, 5570 passed in 448.61s`; the one failure is pre-existing (Problems) |
| `test_loopback_composition_security.py` | `36 failed, 214 passed, 3 skipped`, identical on the unmodified HEAD copy (`allow_tf32` None validation error; pre-existing) |
| `ruff format --check` (10 changed `.py`) | `10 files already formatted` |
| `ruff check` (same 10) | `All checks passed!` |
| `mypy` (5 changed `src` files) | `Success: no issues found in 5 source files` |
| LF endings (changed files) | no CR bytes |

Problems (not caused by a2; fail identically on the unmodified HEAD copy): `test_support_preview_attempt2.py::test_all_query_and_response_identity_fields_remain_bound`; `test_support_preview_attempt2_operator.py` `-global` x3; `test_private_flux_evaluation.py` x2; `test_auto_reference_a8_storage.py` x2; `test_loopback_composition_security.py` x36.

### Mutants (a2; copied allowlist tree, focused tests, `-x`)

| Id | Mutation (changed line) | Result |
|---|---|---|
| M1 | coordinator never skips an ineligible route | KILLED (dev-chain skip test) |
| M2 | composite eligible for a global `pixel_exact` edit | KILLED (allowlist test) |
| M3 | authorization check stays positional (`routes[candidate_index]`) | KILLED (dev-chain test) |
| M4 | all-unsupported chain never ends unsupported | KILLED (no-eligible test) |
| M5 | `_may_advance` backstop ignores the durable mode | KILLED (backstop test) |
| M6 | stored-plan global fact always false | KILLED (global-edit test) |
| M7 | operator ignores the cursor | KILLED (operator first-eligible test) |
| M8 | SUPPORT preflight ignores the global scope | first run SURVIVED (no pixel_exact SUPPORT test existed); `test_support_stage_refusal_follows_the_shared_eligibility_rule` added; rerun KILLED |
| N1 | `composite_automation` drops the route-strategy disjunct | KILLED (N1 test) |
| M10 | exhausted skipped chain parks in review instead of failing | KILLED (no-eligible test) |

### `not_run` (a2)

- Full suite (Ubuntu CI is canonical); the a3 slow fixtures (`test_a3_synthesized_placement.py`, `test_auto_reference_authority.py`, `test_auto_reference_use_guard.py`, `_revocation`, `_one_door`, `_execution`) were out of scope.
- Live, GPU and endpoint tests; the SGLang example end-to-end load (pre-existing prompt-contract error).
- Evidence requalification for the hash scopes above (PM).
- Replays of the `explore` profile beyond the one recorded run.
- Residual refusals (reference_*, dilation-specific) are not skipped; they still stop the job at that route.

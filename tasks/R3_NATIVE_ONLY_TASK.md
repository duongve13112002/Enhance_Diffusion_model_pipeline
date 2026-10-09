# R3-NATIVE-ONLY a1: Qwen and FLUX.2 Klein routes use `native_only`

## Task brief

- **Task name:** R3-NATIVE-ONLY attempt 1 (R-024, R-025, R-172).
- **Responsible role:** Developer (preservation strategy, evidence binding; high-risk).
- **Task difficulty and assigned model:** hard/high-risk; Claude Code, Sonnet 5.5 (`sonnet-implementer-high`), decision 213.
- **Reasoning effort and reason:** agent default; no effort override was set by the PM.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Objective:** Qwen-Image-2.1 and FLUX.2 Klein routes run `native_only` with outside-support drift in `report` mode; SDXL keeps `deterministic_composite`; mixed strategies are admitted in one ordered chain; composite stays selectable per route.
- **Current status:** implemented, tested on the affected set, uncommitted review pending (see Handoff).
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
  1. **Residual (needs a PM decision).** A `pixel_exact` request on a native route that lacks `supports_pixel_exact` ends at terminal stage SUPPORT (`pixel_exact_unsupported`, `UNSUPPORTED`). `_may_advance` admits only PREFLIGHT, so the job pauses `NEEDS_REVIEW` / `candidate_outcome_not_retry_safe` at the first native route and never reaches the composite SDXL route in the dev chain. Fail-closed, tested in `test_native_pixel_exact_request_is_refused_before_the_editor_at_the_support_stage` and `test_pixel_exact_request_pauses_at_a_native_route_instead_of_reaching_the_composite`. Options: admit the SUPPORT-stage `pixel_exact_unsupported` result in `_may_advance`, or order the composite route first. I changed neither.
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

> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-TEST-GAPS-1030: nested_given sweep and review P3 test gaps

Test-only batch (R-261, R-263). Brief: `.tmp/pm-state/briefs/t-test-gaps-1030.msg.md` in the main checkout.

- Origin 1: CI run 41012752892, Hypothesis `nested_given` from a function-level import of a test module that defines module-level `@given` (fixed once in `b41537a4`); 68 latent sites.
- Origin 2: review `.tmp/review/REVIEW_VERIFIER_PRECALL.md` P3 F1 (Gemini-on-generation load refusal untested) and F2 (local listing pinned only with `["local"]`).

## Sweep table

| Site (file:line, enclosing function) | Imported @given module | Reachable from a @given body | Action |
|---|---|---|---|
| `tests/unit/generation_pipeline_doubles.py:229` `plan` | `tests.unit.test_generation_retrieval` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/generation_pipeline_doubles.py:259` `denied_texts` | `tests.unit.test_generation_retrieval` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_attest_listing_paths.py:303` `test_the_arm_stacks_list_claude_with_the_tracked_overlay_and_their_count_behaviour_stays` | `tests.unit.test_generation_verifier_select` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_attest_listing_paths.py:329` `test_writing_claude_into_the_list_moves_a_stack_by_that_one_leaf_only` | `tests.unit` | not proven unreachable (helper/test callable from any module; regex-script miss (`from tests.unit import X`)) | hoisted to module level |
| `tests/unit/test_auto_bundle_v3_service.py:316` `test_concept_path_blob_integrity_fails_closed` | `tests.unit.test_knowledge_auto_bundle_service` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_auto_reference_a8_storage.py:285` `test_lineage_validation_under_b_and_unrelated_write_impact` | `tests.unit` | not proven unreachable (helper/test callable from any module; regex-script miss (`from tests.unit import X`)) | hoisted to module level |
| `tests/unit/test_auto_reference_execution.py:775` `test_finalize_applies_the_configured_identity_bound` | `tests.unit.test_auto_references` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_auto_reference_execution.py:856` `test_finalize_times_the_identity_judge_calls_as_one_stage` | `tests.unit.test_auto_references` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_auto_reference_revocation.py:358` `test_final_acceptance_checks_tombstone_in_its_transaction` | `tests.unit.test_auto_reference_artifacts` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_auto_reference_revocation.py:531` `test_absent_references_retention_lifecycle` | `tests.unit.test_auto_reference_artifacts` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_auto_reference_stage.py:737` `test_audit_splits_reduce_the_placement_repair_budget` | `tests.unit.test_missing_object_placement` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_auto_reference_synthesis.py:533` `test_a_plan_that_already_places_an_object_refuses_another_162b` | `tests.unit.test_missing_object_placement` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_auto_reference_synthesis.py:638` `test_a_review_plan_or_a_cancelled_stage_never_changes_the_plan` | `tests.unit.test_missing_object_placement` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_auto_reference_use_guard.py:476` `test_identity_split_calls_stop_once_a_revocation_commits` | `tests.unit.test_auto_references` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_automatic_add_selection.py:263` `test_two_mugs_with_one_visible_adds_one_and_two_visible_is_refused` | `tests.unit` | not proven unreachable (helper/test callable from any module; regex-script miss (`from tests.unit import X`)) | hoisted to module level |
| `tests/unit/test_automatic_add_selection.py:362` `test_total_established_is_false_for_number_neutral_text` | `tests.unit` | not proven unreachable (helper/test callable from any module; regex-script miss (`from tests.unit import X`)) | hoisted to module level |
| `tests/unit/test_automatic_add_selection.py:394` `test_text_outside_the_english_grammar_is_terminal_with_a_specific_reason` | `tests.unit` | not proven unreachable (helper/test callable from any module; regex-script miss (`from tests.unit import X`)) | hoisted to module level |
| `tests/unit/test_automatic_add_selection.py:444` `test_total_one_is_used_only_when_the_text_certifies_it_property` | `tests.unit` | not proven unreachable (helper/test callable from any module; regex-script miss (`from tests.unit import X`)) | hoisted to module level |
| `tests/unit/test_automatic_add_selection.py:513` `test_ordinal_planner_stage_mismatch_maps_to_the_ordinal_reason` | `tests.unit` | not proven unreachable (helper/test callable from any module; regex-script miss (`from tests.unit import X`)) | hoisted to module level |
| `tests/unit/test_automatic_add_selection.py:615` `test_closed_ordinal_forms_are_read_from_ledger_text` | `tests.unit` | not proven unreachable (helper/test callable from any module; regex-script miss (`from tests.unit import X`)) | hoisted to module level |
| `tests/unit/test_automatic_add_selection.py:625` `test_an_before_a_vowel_ordinal_is_read` | `tests.unit` | not proven unreachable (helper/test callable from any module; regex-script miss (`from tests.unit import X`)) | hoisted to module level |
| `tests/unit/test_automatic_add_selection.py:635` `test_a_group_mixing_a_certified_singular_and_a_bare_plural_is_unestablished` | `tests.unit` | not proven unreachable (helper/test callable from any module; regex-script miss (`from tests.unit import X`)) | hoisted to module level |
| `tests/unit/test_automatic_add_selection.py:656` `test_text_outside_the_closed_ordinal_set_is_not_an_ordinal` | `tests.unit` | not proven unreachable (helper/test callable from any module; regex-script miss (`from tests.unit import X`)) | hoisted to module level |
| `tests/unit/test_automatic_add_selection.py:705` `_c2_group` | `tests.unit` | not proven unreachable (helper/test callable from any module; regex-script miss (`from tests.unit import X`)) | hoisted to module level |
| `tests/unit/test_concept_retrieval_service.py:540` `test_a_cold_warm_pool_fails_the_first_request_closed_and_serves_the_next` | `tests.unit.test_concept_model_pool` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_concept_selection_schema.py:267` `test_bound_assets_equal_the_final_bundles_assets_for_the_keyword` | `tests.unit.test_route_a_binding` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_concept_selection_schema.py:295` `test_a_vetoed_pick_records_only_the_assets_that_stayed_in_the_bundle` | `tests.unit.test_route_a_binding` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_concept_selection_schema.py:307` `test_a_refused_binding_and_an_unbound_pick_clear_every_asset` | `tests.unit.test_route_a_binding` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_count_removal_support.py:388` `mixed_count_request` | `tests.unit.test_count_removal` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_count_removal_support.py:389` `mixed_count_request` | `tests.unit.test_missing_object_placement` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_count_source_counter.py:539` `test_a_re_ask_is_a_new_reservation_under_the_same_worst_case_job_cap` | `tests.unit.test_claude_count_route` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_count_source_counter.py:540` `test_a_re_ask_is_a_new_reservation_under_the_same_worst_case_job_cap` | `tests.unit.test_claude_escalation` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_edit_verifier_listing.py:200` `test_a_claude_count_counter_needs_claude_listed` | `tests.unit.test_count_routes` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_gemini_edit_planner.py:371` `test_the_merged_reply_schemas_project_without_their_local_only_bounds` | `tests.unit.test_merged_vlm_contract` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_gemini_edit_planner.py:449` `test_the_card_parser_re_enforces_the_caption_count_minitems_stated` | `tests.unit.test_concept_cards` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_generation_concept_selection.py:304` `test_a_profile_without_the_arm_switch_does_not_compose_the_stage` | `tests.unit.test_claude_escalation` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_generation_enhancement.py:1507` `test_the_legacy_client_refuses_a_generation_pipeline_enhancer_at_admission` | `tests.unit.test_prompt_enhancement_modes` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_generation_enhancement.py:1521` `test_the_legacy_client_still_admits_a_role_mode_enhancer` | `tests.unit.test_prompt_enhancement_modes` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_generation_pipeline_config.py:431` `_escalated_payload` | `tests.unit.test_claude_escalation` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_generation_pipeline_runtime.py:293` `test_a_tag_style_prompt_is_planned_by_the_model_and_names_its_planner` | `tests.unit.test_generation_planner` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_generation_pipeline_runtime.py:294` `test_a_tag_style_prompt_is_planned_by_the_model_and_names_its_planner` | `tests.unit.test_generation_planner` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_generation_reference_verification_pipeline.py:180` `override` | `tests.unit.test_generation_reference_verification` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_generation_resume_pipeline.py:541` `test_a_graceful_stop_during_a_correction_is_correction_interrupted_under_resume` | `tests.unit.test_generation_correction_stage` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_generation_untrusted_keywords.py:893` `test_the_runtime_appends_the_roster_and_never_runs_the_enhancer` | `tests.unit` | not proven unreachable (helper/test callable from any module; regex-script miss (`from tests.unit import X`)) | hoisted to module level |
| `tests/unit/test_generation_untrusted_keywords.py:910` `test_a_prompt_naming_an_image_index_drops_the_untrusted_references_with_one_cap` | `tests.unit` | not proven unreachable (helper/test callable from any module; regex-script miss (`from tests.unit import X`)) | hoisted to module level |
| `tests/unit/test_generation_untrusted_verifier.py:122` `test_a_trusted_ledgers_requirements_still_reach_the_verifier` | `tests.unit.test_generation_reference_verification` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_generation_verifier_select.py:155` `test_the_tracked_verifier_overlay_on_the_arm_profile_loads_and_names_window_439` | `tests.unit.test_claude_escalation` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_generation_verifier_select.py:794` `test_a_qualified_route_attests_a_local_count_row_but_never_a_primary_claude_one` | `tests.unit.test_count_routes` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_generation_verifier_select.py:844` `test_a_local_report_under_the_primary_gate_is_not_marked_primary` | `tests.unit.test_count_routes` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_generation_verifier_select.py:1128` `overlay_payload` | `tests.unit.test_claude_escalation` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_gpu_preflight_entry_points.py:354` `test_the_preflight_refuses_a_non_empty_count_set_output_unless_resume_names_its_set` | `tests.unit.test_gpu_preflight` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_gpu_preflight_entry_points.py:427` `_with_doubles` | `tests.unit.test_gpu_preflight` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_knowledge_digest_v2.py:588` `test_server_binds_opted_in_batches_without_changing_legacy_wire` | `tests.unit` | not proven unreachable (helper/test callable from any module; regex-script miss (`from tests.unit import X`)) | hoisted to module level |
| `tests/unit/test_merged_vlm_generation_wiring.py:232` `test_a_lone_surrogate_prompt_is_a_closed_input_refusal_in_every_mode` | `tests.unit.test_generation_planner` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_merged_vlm_generation_wiring.py:233` `test_a_lone_surrogate_prompt_is_a_closed_input_refusal_in_every_mode` | `tests.unit.test_generation_planner` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_pcr2_measure.py:1140` `test_the_ledger_admits_forty_measurement_calls_refuses_the_41st_and_gates_run_439` | `tests.unit.test_claude_escalation` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_planner_attribution_deciding.py:180` `test_local_only_failure_has_no_standing_ledger` | `tests.unit.test_claude_escalation` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_planner_attribution_deciding.py:261` `test_concurrent_plans_keep_separate_attempts` | `tests.unit.test_claude_escalation` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_planner_binding_invariants.py:192` `test_illustration_sentences_are_not_registered_probe_prompts` | `tests.unit.test_planner_contract_v3` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_prompt_enhancement_modes.py:646` `client_pieces` | `tests.unit.test_image_generation` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_prompt_enhancement_modes.py:647` `client_pieces` | `tests.unit.test_image_generation` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_provider_windows.py:370` `test_no_committed_legacy_overlay_grants_the_edit_verifier` | `tests.unit.test_call_limit_null` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_r3_a0_scripts.py:415` `test_planner_only_prints_the_attempt_detail_and_reads_it_against_the_prompt` | `tests.unit.test_planner_attempt_detail` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_r3_a3_merge.py:97` `test_automatic_add_without_semantic_guard_spends_no_placement_call` | `tests.unit.test_auto_reference_synthesis` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_r3_a3_merge.py:98` `test_automatic_add_without_semantic_guard_spends_no_placement_call` | `tests.unit.test_missing_object_placement` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_r3_config_499.py:691` `test_cf6_a_second_import_under_another_cloud_use_never_rewrites_a_record` | `tests.unit.test_knowledge_curator_import` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_r3_e2e_preflight.py:2259` `with_send` | `tests.unit.test_generation_reference_send` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_r3_e2e_preflight.py:2285` `test_a_missing_send_plan_fails_when_references_went_to_a_self_hosted_generator` | `tests.unit.test_generation_reference_send` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_r3_e2e_preflight.py:2464` `test_the_send_record_must_carry_the_loaded_profiles_settings` | `tests.unit.test_generation_reference_send` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_r3_e2e_preflight.py:2503` `with_size` | `tests.unit.test_gemini_generator` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_r3_e2e_preflight.py:2504` `with_size` | `tests.unit.test_generation_output_size` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_r3_e2e_preflight.py:2525` `sized_profile` | `tests.unit.test_generation_output_size` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_r3_precision_fix1.py:137` `test_true_tf32_index_build_and_auto_bundle_freeze_agree` | `tests.unit` | not proven unreachable (helper/test callable from any module; regex-script miss (`from tests.unit import X`)) | hoisted to module level |
| `tests/unit/test_reference_multipass_a2.py:232` `test_scoped_allocation_identity_keeps_original_evidence` | `tests.unit.test_auto_references` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_reference_multipass_a2.py:508` `test_the_unlimited_marker_is_omitted_unless_set_and_excludes_a_remainder` | `tests.unit.test_auto_references` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_reference_multipass_a2.py:547` `test_enabled_auto_two_object_chain_real_scoped_allocation` | `tests.unit.test_auto_references` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_reference_refill.py:779` `test_claude_refill_calls_are_counted_in_the_window_under_their_own_role` | `tests.unit.test_claude_merged_escalation` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_relation_envelope.py:1370` `_ledger` | `tests.unit.test_reviewed_ledger_simulation` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_relation_envelope.py:1394` `test_negative_scope_gate` | `tests.unit.test_reviewed_ledger_simulation` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_relation_envelope.py:1440` `_decision_document` | `tests.unit.test_plural_decision_codec` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_relation_envelope.py:1708` `_proposal_packet` | `tests.unit.test_plural_decision_codec` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_relation_envelope.py:1847` `test_proposal_request_refuses_approval_fields_and_missing_preview` | `tests.unit.test_plural_decision_codec` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_relation_envelope.py:2688` `test_plural_evidence_owns_its_validated_decline` | `tests.unit` | not proven unreachable (helper/test callable from any module; regex-script miss (`from tests.unit import X`)) | hoisted to module level |
| `tests/unit/test_sam3_warm_pool.py:519` `_warm_settings` | `tests.unit.test_warm_pool_config` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_sam3_warm_pool.py:546` `test_the_profile_values_reach_the_service_policy` | `tests.unit.test_warm_pool_config` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_support_preview_wp8.py:55` `test_owned_sam_preview_lifecycle_closes_five_sessions_and_failure` | `tests.unit.test_wp8_live_runtime` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_verifier_attestation.py:288` `_route_of` | `tests.unit.test_count_routes` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_vlm_diagnostic.py:1728` `test_sqlite_provenance_contention_leaves_loop_available` | `tests.unit.test_sqlite_driver` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_vlm_selection.py:509` `test_generation_uses_plain_fallback_and_records_reason` | `tests.unit.test_image_generation` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |
| `tests/unit/test_vlm_selection.py:510` `test_generation_uses_plain_fallback_and_records_reason` | `tests.unit.test_image_generation` | not proven unreachable (helper/test callable from any module; listed by PM script) | hoisted to module level |

Reachability was not decided site by site: a hoisted import is behaviour-neutral, so every site is moved
(none proven unreachable). Line numbers are those before the edit. The PM script lists 73 sites (regex
`from tests.X import`); the AST guard found 17 more of the form `from tests.unit import test_x as y`
(7 files), so the sweep covers 90 sites in 48 files. No allowlist entry remains.

## Results

- **Guard:** `tests/unit/test_no_lazy_given_test_imports.py` (AST scan of `tests/**`; empty allowlist with a
  stale-entry check; detector and scan self-tests). It sees `from X import m`, `import X` and
  `from tests.unit import m`.
- **P3 F1:** `test_gemini_edit_profiles.py`: the load refusal (window rule answers first at load) and a direct
  call of `_validate_gemini_verifier` on a profile whose pipeline is switched on afterwards, with the
  disabled-pipeline counterpart. At load, the window rule `config.py:11240` pre-empts `config.py:11629`, so
  mutant A is only killable through the direct call.
- **P3 F2:** `test_generation_verifier_select.py::test_the_local_verifier_source_takes_the_profiles_attesting_list_verbatim`
  (`["claude","local"]`, `["local","claude"]`). `[]` and `["claude"]` cannot be loaded for a local pipeline
  (reference verification must list `local`), so they are not parametrised.
- **Mutants (scratch copy, removed):** A (drop pipeline clause at `config.py:11629`) killed by the direct-call test;
  C (`("local",)` at `generation_pipeline_runtime.py:1592`) killed by both new F2 cases; guard G1
  (`target.id == "given_"`) killed by the detector test; G2 (`startswith("tests.")` -> `False`) killed by the
  scan self-test.
- **Checks:** ruff check: All checks passed; `ruff format --check tests`: 1018 files already formatted;
  mypy (project config, src only): Success, 451 source files. Per-file isolated runs, `-p no:randomly -n 2`,
  private basetemp: see the next section.

## Isolated per-file runs (`-p no:randomly -n 2`, test_slot, one process per file)

- Pass 1, 41 files: all passed except `test_gemini_edit_planner.py` (INTERNALERROR from a basetemp clash between two of my own parallel batches; 24 passed on rerun) and the non-test `generation_pipeline_doubles.py` (no tests).
- Pass 2, 19 files (the guard, both P3 files, `test_generation_verifier_precall`, `test_auto_reference_use_guard`, the 7 files hoisted by the AST pass, `test_tracked_config_sweep`, `test_config_key_effect`, `test_json_depth`, `test_evidence_hash_scopes`, `test_call_limit_null`, `test_vlm_provider_neutral`, `test_attest_listing_paths`): 0 failed.
- The wider `rg -l "configs/" tests` sweep beyond these files is `not_run`: no config file changed.
- No change under `src/`, `scripts/`, `configs/`; nothing left running; scratch removed.

"""R3-A3 tracked attack table (acceptance criterion 13).

Every A3-relevant pre-mortem attack (`tasks/archive/closed-20261231/R3_AUTO_RETRIEVAL_PREMORTEM.md`)
and every named limit maps to the tests that pin it. This file only proves the table stays
honest: each named test exists, so renaming or deleting a pinning test fails here.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from typing import cast

import pytest

ROWS: dict[str, tuple[str, ...]] = {
    "ATK-NEG-01": (
        "keywords::test_a_denied_entity_without_a_typed_negative_never_yields_a_keyword_neg_01",
        "keywords::test_declared_negative_entity_is_excluded_in_any_language",
        # Two cue-word entries are retired (see RETIRED_ENTRIES).
    ),
    "ATK-NEG-02": (
        "keywords::test_a_removed_entity_never_yields_a_keyword_neg_02",
        "execution::test_forged_remove_binding_is_refused_on_durable_reload_t7",
        "synthesis::test_the_decision_table_d13",
        "synthesis::test_a_matching_object_with_a_planner_edit_follows_the_trigger",
    ),
    "ATK-NEG-03": (
        "keywords::test_a_trusted_count_of_at_least_one_keeps_the_keyword_neg_03",
        # Decision 538: an unreadable count no longer excludes by itself; only a carried zero
        # does (``test_a_zero_count_yields_no_keyword``), a non-zero or missing count keeps it.
        "keywords::test_a_nonzero_or_missing_carried_count_never_excludes",
        "keywords::test_a_zero_count_yields_no_keyword",
    ),
    "ATK-NEG-04": (
        "references::test_extras_of_another_identity_never_join_a_keyword_neg_04",
        "references::test_allocation_invariants_property",
    ),
    "ATK-NEG-05": ("references::test_a_negative_role_never_reaches_an_editor_neg_05",),
    "ATK-NEG-06": (
        "keywords::test_a_denial_form_without_a_typed_negative_excludes_only_its_keyword_neg_06",
        "stage::test_unproven_negation_scope_retrieves_nothing",
    ),
    "ATK-ID-01": (
        "client::test_the_bundle_is_bound_to_the_job_ledger_and_request_id_01",
        "execution::test_durable_evidence_is_rebound_to_the_ledger_and_plan",
        "stage::test_forged_automatic_evidence_cannot_reach_the_composer",
        "execution::test_missing_audit_reply_fails_durable_reload_t9",
    ),
    "ATK-ID-04": (
        "client::test_blob_header_and_content_digests_are_checked",
        "client::test_a_tampered_bundle_is_an_integrity_failure",
        "references::test_material_integrity_is_checked_i5",
        "execution::test_stored_material_is_reloaded_and_rechecked_i5",
    ),
    "ATK-ID-05": (
        "references::test_a_shared_reference_is_sent_once_and_only_for_one_subject",
        "execution::test_automatic_references_never_repeat_or_replace_reviewed_ones",
    ),
    "ATK-ID-07": (
        "references::test_whole_set_drops_run_text_only_and_record_every_reference",
        "execution::test_route_conditions_drop_every_reference",
    ),
    "ATK-ID-09": (
        "references::test_an_unconfirmed_identity_never_passes_fail_04_id_09",
        "references::test_a_confirmed_identity_keeps_the_pass_and_binds_the_record",
        "execution::test_finalize_applies_the_configured_identity_bound",
    ),
    # CON-01 (snapshot activation mid-retrieval) is A2's: one request per job.
    "ATK-CON-02": (
        "references::test_rights_expiring_just_after_the_horizon_are_still_sent_con_02",
        "client::test_an_expired_bundle_is_refused_con_02",
        "execution::test_route_conditions_drop_every_reference",
    ),
    "ATK-CON-03": (
        "client::test_bounded_retries_on_retryable_statuses_then_success_d15",
        "client::test_retries_stop_at_max_attempts",
    ),
    "ATK-CON-04": (
        "client::test_cancellation_is_checked_before_and_while_reading",
        "client::test_a_blob_longer_than_its_frozen_size_is_refused_while_streaming",
        "stage::test_cancellation_stops_before_retrieval_and_audit",
        "stage::test_runtime_persists_the_exact_bundle_and_blobs_before_the_evidence",
    ),
    "ATK-CON-05": (
        "audit::test_qwen_inline_judge_leases_one_client_per_call_with_its_stage",
        "stage::test_caller_cancellation_waits_for_the_stage_thread",
    ),
    "ATK-PRO-01": (
        "config::test_client_url_refusals",
        "config::test_a_non_canonical_url_is_refused_in_the_profile",
        "client::test_the_key_is_never_in_repr_or_errors",
        "client::test_bearer_value_comes_only_from_a_loaded_secret",
    ),
    "ATK-PRO-03": (
        "client::test_the_bundle_limit_is_enforced_while_streaming_pro_03",
        "client::test_a_declared_oversized_length_is_refused_before_reading_pro_03",
        "client::test_blob_bounds_are_checked_before_any_download",
    ),
    "ATK-PRO-04": ("client::test_a_digest_matching_non_raster_blob_is_refused_pro_04",),
    "ATK-PRO-06": (
        "config::test_client_url_normalization",
        "client::test_only_local_valid_requests_are_sent",
    ),
    "ATK-FAIL-01": (
        "stage::test_retrieval_failure_is_text_only_and_capped_fail_01",
        "references::test_evidence_caps_turn_a_pass_into_review_fail_01",
    ),
    "ATK-FAIL-02": (
        "client::test_blob_header_and_content_digests_are_checked",
        "stage::test_no_op_with_an_audited_gap_becomes_review_fail_02",
        "execution::test_missing_or_extra_stored_blobs_fail_closed_d16",
    ),
    "ATK-FAIL-03": ("audit::test_an_omitted_keyword_is_never_a_pass_fail_03",),
    "ATK-FAIL-04": ("references::test_an_unconfirmed_identity_never_passes_fail_04_id_09",),
    "ATK-FAIL-05": (
        "references::test_whole_set_drops_run_text_only_and_record_every_reference",
        "execution::test_route_conditions_drop_every_reference",
    ),
    "ATK-FAIL-06": (
        "audit::test_over_capacity_splits_within_extra_calls_else_unsupported_fail_06",
        "config::test_auto_audit_images_must_fit_one_managed_qwen_slot",
    ),
    "ATK-FAIL-07": (
        "references::test_ties_break_by_score_then_record_id_fail_07",
        "references::test_allocation_invariants_property",
    ),
    # Prompt safety (criterion 11; A1 residuals F1 and F1b).
    "A1-F1": (
        # Two digit/index-refusal entries are retired (see RETIRED_ENTRIES).
        "synthesis::test_plan_text_naming_an_image_refuses_every_reference_edit_i3",
    ),
    "A1-F1b": (
        "safety::"
        "test_a_subject_with_punctuation_symbols_controls_blank_or_excess_length_is_not_safe",
        "synthesis::test_an_unsafe_subject_refuses_every_reference_edit_t3",
        "references::test_unsafe_curator_transfer_text_is_never_sent",
    ),
    # Off mode is inert (criterion 1, invariant I1).
    "I1-off": (
        "config::test_every_tracked_correction_profile_declares_references_off",
        "config::test_off_mode_keeps_the_configuration_dump_unchanged",
        "stage::test_off_mode_outcome_and_bundle_bytes_omit_the_field",
        "execution::test_off_reads_nothing_and_changes_nothing",
        "stage::test_curator_bundle_flag_prevents_all_automatic_retrieval_t6",
    ),
    # Named limits: each pinned by a test of the refusing or conservative behaviour.
    "L1-synthesis-off-by-default": ("synthesis::test_both_switches_in_both_triggers",),
    "L2-no-facets": (
        "stage::test_mismatch_trigger_audits_matched_keywords_and_records_the_bundle",
    ),
    "L3-negation-lexicon": (
        "keywords::test_a_denial_form_without_a_typed_negative_excludes_only_its_keyword_neg_06",
    ),
    "L4-english-image-nouns": ("safety::test_word_pointers_also_require_a_model_reading",),
    # L5: the FLUX/Qwen prompt budget is checked at edit time with the final prompt and
    # the sent references; the existing route tests pin that refusal.
    "L5-edit-time-budget": (
        "flux_budget::test_reference_plan_uses_its_own_exact_compiler_and_budget",
        "qwen_preflight::test_qwen_route_budget_counts_every_ordered_reference",
    ),
    "L6-covering-edit-names-entity": (
        "synthesis::test_a_matching_object_with_a_planner_edit_follows_the_trigger",
    ),
}


# Prior review findings stay linked to regressions; superseded AST mutants now
# prove runtime inaccessibility rather than discovery of every possible Python reader.
ROWS.update(
    {
        "A1-T1-R1-F1": (
            "synthesis::"
            "test_a_mismatch_keyword_without_an_edit_gets_one_synthesized_replace_edit_t1",
        ),
        "A1-T2-R1-F2": (
            "keywords::test_stated_attributes_and_facets_come_from_trusted_attribute_dependents_t2",
        ),
        "A1-T3-R1-F4-R2-F1": (
            "safety::"
            "test_a_subject_with_punctuation_symbols_controls_blank_or_excess_length_is_not_safe",
        ),
        "A1-T4-R1-F3": (
            "keywords::test_a_denial_form_without_a_typed_negative_excludes_only_its_keyword_"
            "neg_06",
        ),
        "A1-T5-R2-F2": (
            "client::"
            "test_a_cancel_during_a_blocked_read_shuts_the_socket_and_closes_the_response_t5",
        ),
        "A1-T6-R1-F5-R2-F3": (
            "stage::test_explicit_references_keep_their_path_d17",
            "stage::test_curator_bundle_flag_prevents_all_automatic_retrieval_t6",
        ),
        "A1-T7-R1-F6": ("execution::test_forged_remove_binding_is_refused_on_durable_reload_t7",),
        # The profile-digest test was renamed when explicit verifier trust joined the pinned
        # digests (GEN-RESUME a1); its off-mode assertions are unchanged.
        "A1-T8-R1-F7": (
            "off_golden::test_off_mode_profile_digests_include_explicit_verifier_trust",
            "off_golden::test_off_mode_gate_bytes_equal_the_base_bytes",
        ),
        "A1-T9-R2-F4": ("artifacts::test_raw_reply_persistence_binds_stage_job_and_digest",),
        "A1-T10-R2-F5": ("config::test_client_url_refusals",),
        "A1-T11-R2-N5": ("artifacts::test_terminal_purge_keeps_metadata_and_other_artifacts",),
        "A2-F1-A3-F1": ("use_guard::test_every_revocation_point_is_refused",),
        "A2-F2": ("revocation::test_absent_references_retention_lifecycle",),
        "A4-F1": ("authority::test_public_construction_and_copying_cannot_mint_authority",),
        "A4-F2-S1-S2-A5-S1-S2-S3": (
            "one_door::test_serialization_vars_variadics_and_copies_cannot_extract_bytes",
        ),
        "A4-F3": ("authority::test_every_exception_exit_rechecks_and_releases",),
        "A4-R1": ("authority::test_revocation_leaves_no_derived_candidate_bytes",),
        "A4-Gemini-F2": (
            "authority::test_identity_missing_authority_uses_the_same_revocation_error",
        ),
        "A5-F1": (
            "one_door::test_mint_resolves_registered_exact_authorization",
            "one_door::test_model_copy_cannot_replace_approved_material_with_validated_bytes",
        ),
        "A5-F2": (
            "one_door::test_serialization_vars_variadics_and_copies_cannot_extract_bytes",
            "reader_inventory::test_only_the_materializer_can_call_the_store_automatic_image_door",
        ),
        "6a-full-lease-binding": ("one_door::test_every_store_lease_binding_is_required",),
        "6a-transform": (
            "one_door::test_composite_and_cap_transform_chain_recreates_each_bound_digest",
        ),
        "6a-redaction": (
            "one_door::test_materialized_input_is_frozen_redacted_and_never_a_validation_input",
        ),
        "6a-clock-config": ("one_door::test_nondefault_lease_ttl_and_margin_are_enforced",),
        "6a-fix-F1": (
            "consumer_lifetime::test_real_images_adapter_transports_automatic_input",
            "consumer_lifetime::test_worker_context_and_late_read_refusal",
        ),
        "6a-fix-F2": (
            "consumer_lifetime::test_preparation_and_validation_inputs_do_not_retain_plain_bytes",
            "consumer_lifetime::test_qwen_transport_is_the_only_plain_encoding_lifetime",
            "consumer_lifetime::test_gemini_encoding_exists_only_during_real_invocation",
        ),
        "6a-fix-F3": (
            "consumer_lifetime::test_fresh_resolution_cannot_return_bytes_after_admission_ends",
        ),
        "6a-fix-N1": (
            "consumer_lifetime::test_maintenance_reads_are_classified_and_export_metadata_only",
        ),
        "6a-fix-N2": ("consumer_lifetime::test_interleaving_diagnostic_names_early_result",),
    }
)

# Attempt 7: the single release gate. Both reproduced P1 classes and every attack of the
# Gemini pre-mortem (`tasks/archive/closed-20261231/R3_A3_A7_PREMORTEM_GEMINI.md`) map to tracked
# tests; the attacks declared out of scope are listed in A7_DECLARED_BOUNDARY with their reason.
ROWS.update(
    {
        "A7-R2-F1": (
            "release_gate::test_f1_cancelled_images_preflight_is_refused_while_the_owner_drains",
            "release_gate::test_cancelling_admitted_work_revokes_synchronously_before_any_drain",
            "consumer_lifetime::test_worker_context_and_late_read_refusal",
        ),
        "A7-R2-F2": (
            "release_gate::test_f2_encoding_that_crosses_the_deadline_is_refused_at_the_gate",
            "release_gate::"
            "test_f2_gemini_transport_is_not_invoked_when_encoding_crosses_the_deadline",
            "release_gate::"
            "test_f2_qwen_transport_is_not_invoked_when_encoding_crosses_the_deadline",
            "reader_inventory::test_hand_off_computes_no_encoding_under_the_lock",
        ),
        "A7-ATK-CON-01": (
            "release_gate::test_f1_cancelled_images_preflight_is_refused_while_the_owner_drains",
        ),
        "A7-ATK-CON-02": (
            "consumer_lifetime::test_worker_context_and_late_read_refusal",
            "release_gate::test_visual_verifier_timeout_refuses_the_late_qwen_call",
        ),
        "A7-ATK-CON-03": (
            "release_gate::test_cancel_racing_the_gate_never_admits_after_cancel_returned",
            "release_gate::test_release_interleavings_property",
            "release_gate::test_every_event_at_every_point_is_pinned",
        ),
        "A7-ATK-CON-04": ("release_gate::test_gemini_retry_passes_the_gate_again_or_is_refused",),
        "A7-ATK-CON-05": (
            "release_gate::test_async_invocation_follows_the_handoff_and_is_cleared_after_awaiting",
        ),
        "A7-ATK-CON-06": (
            "release_gate::test_f1_cancelled_images_preflight_is_refused_while_the_owner_drains",
            "release_gate::test_cancelling_admitted_work_revokes_synchronously_before_any_drain",
        ),
        "A7-ATK-CON-07": (
            "release_gate::test_base_exceptions_propagate_unchanged_and_clear_the_release",
        ),
        "A7-ATK-CON-08": ("release_gate::test_admitted_worker_thread_ends_after_its_work",),
        "A7-ATK-TOC-01": (
            "release_gate::test_f2_encoding_that_crosses_the_deadline_is_refused_at_the_gate",
            "reader_inventory::test_hand_off_computes_no_encoding_under_the_lock",
        ),
        "A7-ATK-TOC-02": (
            "release_gate::test_multi_field_plan_is_refused_whole_and_partial_material_is_cleared",
        ),
        "A7-ATK-TOC-03": ("release_gate::test_gemini_retry_passes_the_gate_again_or_is_refused",),
        "A7-ATK-TOC-04": (
            "release_gate::test_async_invocation_follows_the_handoff_and_is_cleared_after_awaiting",
            "consumer_lifetime::test_real_images_adapter_transports_automatic_input",
        ),
        "A7-ATK-TOC-05": (
            "release_gate::"
            "test_handoff_commits_under_the_lock_and_a_scope_exit_leaves_handed_releases_owned",
        ),
        "A7-ATK-TOC-06": (
            "release_gate::test_refusal_errors_carry_no_reference_bytes",
            "release_gate::test_release_interleavings_property",
        ),
        "A7-ATK-ID-01": ("release_gate::test_concurrent_admissions_are_distinct",),
        "A7-ATK-ID-02": (
            "release_gate::test_finished_admission_and_copied_worker_context_are_refused",
        ),
        "A7-ATK-ID-03": (
            "release_gate::test_finished_admission_and_copied_worker_context_are_refused",
        ),
        "A7-ATK-ID-04": ("use_guard::test_dispatch_never_nests_or_waits",),
        "A7-ATK-ID-05": (
            "one_door::test_every_store_lease_binding_is_required",
            "authority::test_foreign_store_or_job_never_dispatches_revoked_bytes",
        ),
        "A7-ATK-PRO-01": (
            "consumer_lifetime::test_real_images_adapter_transports_automatic_input",
            "release_gate::test_sync_images_transport_failure_clears_the_multipart_parts",
        ),
        "A7-ATK-PRO-02": (
            "consumer_lifetime::test_gemini_sdk_body_debug_refuses_automatic_references",
        ),
        "A7-ATK-PRO-03": ("release_gate::test_visual_verifier_timeout_refuses_the_late_qwen_call",),
        "A7-ATK-PRO-04": ("release_gate::test_identity_split_calls_each_pass_the_gate",),
        "A7-ATK-PRO-05": (
            "release_gate::test_release_boundary_is_exactly_the_lease_deadline",
            "one_door::test_nondefault_lease_ttl_and_margin_are_enforced",
        ),
        "A7-ATK-PRO-06": (
            "release_gate::test_sync_images_transport_failure_clears_the_multipart_parts",
        ),
        "A7-ATK-FAIL-01": (
            "release_gate::test_multi_field_plan_is_refused_whole_and_partial_material_is_cleared",
        ),
        "A7-ATK-FAIL-02": (
            "release_gate::test_release_refusals_are_never_masked_as_consumer_failures",
        ),
        "A7-ATK-FAIL-03": ("release_gate::test_refusal_releases_the_lease_so_a_purge_can_proceed",),
        "A7-ATK-FAIL-04": (
            "release_gate::test_admission_state_machine_is_thread_safe_and_irreversible",
        ),
        "A7-ATK-FAIL-05": ("release_gate::test_refusal_errors_carry_no_reference_bytes",),
        "A7-ATK-BYP-01": (
            "release_gate::test_no_accessor_outside_the_gate_returns_automatic_bytes",
            "one_door::test_serialization_vars_variadics_and_copies_cannot_extract_bytes",
        ),
        "A7-ATK-BYP-02": (
            "reader_inventory::test_release_recipe_exposes_no_byte_returning_method",
        ),
        "A7-ATK-BYP-03": (
            "reader_inventory::test_only_the_materializer_can_call_the_store_automatic_image_door",
            "reader_inventory::"
            "test_every_byte_return_and_transport_path_goes_through_the_release_gate",
        ),
        "A7-ATK-BYP-04": (
            "release_gate::test_no_accessor_outside_the_gate_returns_automatic_bytes",
        ),
    }
)

# Attempt 7 fix: the Sol round-1 findings, fixed as classes (one linearization protocol
# under AUTHORITY_LOCK, synchronous cancellation and close, no lock across transport I/O,
# a reference-level producer inventory). Each row's first test is the reviewer's
# reproduction turned into a tracked regression that fails on f053381.
ROWS.update(
    {
        "A7F-SOL-F1": (
            "linearization::test_task_cancel_revokes_before_the_owner_resumes",
            "linearization::test_visual_lifetime_end_refuses_the_late_qwen_call",
            "linearization::test_images_close_refuses_release_before_any_drain",
            "linearization::test_lapsed_wait_revokes_before_the_owner_resumes",
            "linearization::test_every_consumer_close_revokes_its_live_operation",
            "linearization::"
            "test_operation_group_revokes_children_and_marks_normal_completion_closed",
        ),
        "A7F-SOL-F2": (
            "linearization::test_revocation_racing_the_final_check_is_linearized",
            "linearization::test_handoff_linearization_property",
            "linearization::test_every_lifetime_event_at_every_point_is_pinned",
        ),
        "A7F-SOL-F3": (
            "linearization::"
            "test_sync_sdk_receives_span_many_read_timeouts_while_the_lock_stays_free",
            "release_gate::"
            "test_handoff_commits_under_the_lock_and_a_scope_exit_leaves_handed_releases_owned",
            "reader_inventory::test_hand_off_computes_no_encoding_under_the_lock",
        ),
        "A7F-SOL-N1": (
            "reader_inventory::test_every_producer_reference_is_inventoried",
            "reader_inventory::"
            "test_an_added_producer_reference_or_redirected_transport_changes_the_inventory",
        ),
    }
)

# Declared boundary (brief, 2026-10-08): reflection and private-state forgery are out of
# scope, so the AST inventory is a secondary allowlist and ATK-BYP-05 has no runtime test.
A7_DECLARED_BOUNDARY = {
    "A7-ATK-BYP-05": "reflection/private-state forgery is outside the declared boundary",
}


def test_declared_boundary_attacks_are_named_and_not_promoted_to_pass():
    assert set(A7_DECLARED_BOUNDARY) == {"A7-ATK-BYP-05"}
    assert not set(A7_DECLARED_BOUNDARY) & set(ROWS)
    assert all(A7_DECLARED_BOUNDARY.values())


# Explicitly deferred by PM: these are open, not claimed fixed by a passing test.
DEFERRED_REVIEW_FINDINGS = {
    "A5-F3": "6b pending publication obligation and reconciliation before purge completion",
    "A5-F4": "6b durable expired/revoked/unverifiable outcome and retained-output drain",
    "A5-R1": "6b success-exit rights outcome ownership; current exit still refuses",
    "A1-W1": "Documentation claims corrected in attempt 2; no runtime defect",
}


def test_deferred_review_findings_are_named_and_not_promoted_to_pass():
    assert set(DEFERRED_REVIEW_FINDINGS) == {"A5-F3", "A5-F4", "A5-R1", "A1-W1"}
    assert not set(DEFERRED_REVIEW_FINDINGS) & set(ROWS)
    assert all(DEFERRED_REVIEW_FINDINGS.values())


# Aliases keep each row on one line; anything else is test_auto_reference_<alias>.
_MODULES = {
    "references": "test_auto_references",
    "flux_budget": "test_flux_correction_prompt_budget",
    "qwen_preflight": "test_qwen_prompt_preflight",
    "release_gate": "test_auto_reference_release_gate",
}


def _resolve(entry: str) -> Callable[..., object]:
    alias, function_name = entry.split("::")
    module_name = _MODULES.get(alias, f"test_auto_reference_{alias}")
    module = importlib.import_module(f"tests.unit.{module_name}")
    function = getattr(module, function_name, None)
    assert callable(function), entry
    return cast(Callable[..., object], function)


@pytest.mark.parametrize("row", sorted(ROWS))
def test_every_attack_row_names_existing_tests(row: str) -> None:
    entries = ROWS[row]
    assert entries, row
    for entry in entries:
        assert _resolve(entry).__name__.startswith("test_"), entry


# Entries whose rule-based attack form was retired by the language-model-first decisions (629 to
# 632: model reading, no rule-based checker). A retired entry names the row it left, the commit
# that removed its test, the decisions, the tests that protect what remains (empty = no current
# test) and what is no longer protected. It is not a pass: the old test is gone and must stay gone.
RETIRED_ENTRIES: dict[str, tuple[str, str, str, tuple[str, ...], str]] = {
    "safety::test_a_form_with_a_digit_or_an_index_is_refused_in_every_position": (
        "A1-F1",
        "bf4872d4",
        "629, 630",
        ("synthesis::test_plan_text_naming_an_image_refuses_every_reference_edit_i3",),
        "digit or index text is data now (free_text_is_safe is True); only a model-labelled "
        "unsafe path refuses; the digit form itself has no refusing test",
    ),
    "safety::test_a_numeric_character_refuses_wherever_it_sits_and_whatever_the_language": (
        "A1-F1",
        "bf4872d4",
        "629, 630",
        ("synthesis::test_plan_text_naming_an_image_refuses_every_reference_edit_i3",),
        "a numeric character is data in any script; no code refuses it, no refusing test",
    ),
    "keywords::test_negative_requirement_taints_its_target_and_segment_neg_01": (
        "ATK-NEG-01",
        "cbebd5be",
        "629, 630",
        (
            "keywords::test_a_denied_entity_without_a_typed_negative_never_yields_a_keyword_neg_01",
            "keywords::test_declared_negative_entity_is_excluded_in_any_language",
        ),
        "code no longer taints a target from a negative dependency (the successor asserts the "
        "target is kept); exclusion comes only from the model-declared negative entity",
    ),
    "keywords::test_negation_never_yields_a_keyword_property": (
        "ATK-NEG-01",
        "cbebd5be",
        "629, 630",
        (
            "keywords::test_a_denied_entity_without_a_typed_negative_never_yields_a_keyword_neg_01",
            "keywords::test_declared_negative_entity_is_excluded_in_any_language",
        ),
        "the property generated cue-word denials and checked cue words in the text (a word "
        "list); no property test remains, the two examples pin 5 languages plus 10 denial forms",
    ),
}


@pytest.mark.parametrize("entry", sorted(RETIRED_ENTRIES))
def test_a_retired_entry_is_named_gone_and_its_protection_is_real(entry: str) -> None:
    row, commit, decisions, protectors, note = RETIRED_ENTRIES[entry]
    assert row in ROWS and entry not in ROWS[row]
    assert not any(entry in entries for entries in ROWS.values())
    assert commit and decisions and note
    with pytest.raises(AssertionError):
        _resolve(entry)  # a returning test must move back into its row, not stay "retired"
    for protector in protectors:
        assert protector in ROWS[row], protector
        assert _resolve(protector).__name__.startswith("test_")

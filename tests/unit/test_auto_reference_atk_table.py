"""R3-A3 tracked attack table (acceptance criterion 13).

Every A3-relevant pre-mortem attack (`tasks/R3_AUTO_RETRIEVAL_PREMORTEM.md`) and every
named limit maps to the tests that pin it. This file only proves the table stays
honest: each named test exists, so renaming or deleting a pinning test fails here.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from typing import cast

import pytest

ROWS: dict[str, tuple[str, ...]] = {
    "ATK-NEG-01": (
        "keywords::test_a_negated_entity_never_yields_a_keyword_neg_01",
        "keywords::test_negative_requirement_taints_its_target_and_segment_neg_01",
        "keywords::test_negation_never_yields_a_keyword_property",
    ),
    "ATK-NEG-02": (
        "keywords::test_a_removed_entity_never_yields_a_keyword_neg_02",
        "execution::test_forged_remove_binding_is_refused_on_durable_reload_t7",
        "synthesis::test_the_decision_table_d13",
        "synthesis::test_a_matching_object_with_a_planner_edit_follows_the_trigger",
    ),
    "ATK-NEG-03": (
        "keywords::test_a_trusted_count_of_at_least_one_keeps_the_keyword_neg_03",
        "keywords::test_an_unproven_count_yields_no_keyword",
        "keywords::test_a_zero_count_yields_no_keyword",
    ),
    "ATK-NEG-04": (
        "references::test_extras_of_another_identity_never_join_a_keyword_neg_04",
        "references::test_allocation_invariants_property",
    ),
    "ATK-NEG-05": ("references::test_a_negative_role_never_reaches_an_editor_neg_05",),
    "ATK-NEG-06": (
        "keywords::test_unsupported_denial_refuses_every_keyword_neg_06",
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
        "safety::test_every_a1_sweep_form_names_an_image",
        "safety::test_noun_separator_numeral_spellings_always_name_an_image_property",
        "synthesis::test_plan_text_naming_an_image_refuses_every_reference_edit_i3",
    ),
    "A1-F1b": (
        "safety::test_a_safe_subject_never_names_an_image_property",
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
    "L3-negation-lexicon": ("keywords::test_unsupported_denial_refuses_every_keyword_neg_06",),
    "L4-english-image-nouns": (
        "safety::test_conservative_over_approximation_is_a_pinned_limit_l4",
    ),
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
        "A1-T3-R1-F4-R2-F1": ("safety::test_a_safe_subject_never_names_an_image_property",),
        "A1-T4-R1-F3": ("keywords::test_unsupported_denial_refuses_every_keyword_neg_06",),
        "A1-T5-R2-F2": (
            "client::"
            "test_a_cancel_during_a_blocked_read_shuts_the_socket_and_closes_the_response_t5",
        ),
        "A1-T6-R1-F5-R2-F3": (
            "stage::test_explicit_references_keep_their_path_d17",
            "stage::test_curator_bundle_flag_prevents_all_automatic_retrieval_t6",
        ),
        "A1-T7-R1-F6": ("execution::test_forged_remove_binding_is_refused_on_durable_reload_t7",),
        "A1-T8-R1-F7": ("off_golden::test_off_mode_profile_digests_equal_the_base_bytes",),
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

"""The R3-P pre-mortem catalogue as a tracked test table (decision 130).

Every attack in ``tasks/R3_BOUNDED_DRIFT_PREMORTEM.md`` maps to the tests that close it
or to a named residual whose limit test pins the documented blind spot. The checks
below fail when an attack is added, dropped or renamed, or when a named test is gone.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[2]
PREMORTEM = ROOT / "tasks" / "R3_BOUNDED_DRIFT_PREMORTEM.md"


class Row(NamedTuple):
    attack: str
    tests: tuple[str, ...]
    residual: str | None = None


M = "test_bounded_drift_metrics"
V = "test_technical_verifier_bounded_drift"
G = "test_result_gate_preservation"
P = "test_correction_pipeline_bounded_drift"
C = "test_composition_bounded_drift"
F = "test_config_bounded_drift"
S = "test_support_assembly"

TABLE: tuple[Row, ...] = (
    Row(
        "ATK-MBS-01",
        (
            f"{M}::test_small_object_deletion_outside_support_fails",
            f"{V}::test_native_outside_object_deletion_is_not_completed_with_failed_evidence",
        ),
    ),
    Row(
        "ATK-MBS-02",
        (f"{M}::test_residual_texture_swap_below_the_pixel_tolerance_passes",),
        "R-MBS-02",
    ),
    Row("ATK-MBS-03", (f"{M}::test_local_colour_flip_fails_local_and_tile_limits",)),
    Row("ATK-MBS-04", (f"{M}::test_residual_single_glyph_edit_detection_floor",), "R-MBS-04"),
    Row("ATK-MBS-05", (f"{M}::test_boundary_halo_fails_the_band_limit",)),
    Row(
        "ATK-MBS-06",
        (f"{M}::test_residual_thin_line_erasure_below_the_downsample_scale",),
        "R-MBS-06",
    ),
    Row("ATK-MBS-07", (f"{M}::test_one_pixel_shift_is_aligned_and_three_pixel_shift_fails",)),
    Row(
        "ATK-MBS-08",
        (
            f"{M}::test_sliver_tile_merges_into_its_neighbour",
            f"{M}::test_tile_sliver_corruption_is_merged_and_caught_by_the_component_floor",
            f"{M}::test_isolated_sliver_tile_is_judged_alone_fail_closed",
        ),
    ),
    Row(
        "ATK-MSB-01",
        (
            f"{V}::test_full_canvas_support_is_refused_in_every_mode",
            "test_composite_pipeline::test_full_support_mask_is_an_advanceable_precall_rejection",
        ),
    ),
    # Support/plan binding is unchanged (triage 7): a mask whose digest differs from the
    # reviewed candidate, an inverted one included, is refused at assembly.
    Row(
        "ATK-MSB-02",
        (f"{S}::test_detector_box_may_differ_from_mask_bounds_but_mask_digest_may_not",),
    ),
    Row("ATK-MSB-03", (f"{S}::test_protected_overlap_stops_as_conflict",)),
    Row(
        "ATK-MSB-04",
        (
            f"{V}::test_format_parity_refuses_an_ambiguous_candidate",
            f"{V}::test_ambiguous_source_is_refused_by_the_parity_gate",
            f"{C}::test_native_precall_refuses_an_ambiguous_source",
        ),
    ),
    Row("ATK-MSB-05", (f"{V}::test_format_parity_refuses_an_ambiguous_candidate",)),
    Row(
        "ATK-MSB-06",
        (
            f"{V}::test_format_parity_refuses_an_ambiguous_candidate",
            f"{V}::test_residual_identical_icc_profiles_are_measured_as_srgb",
        ),
        "R-ICC-1",
    ),
    Row(
        "ATK-MSB-07",
        (
            f"{V}::test_format_parity_refuses_an_ambiguous_candidate",
            f"{V}::test_fixed_canvas_candidate_needs_review_for_bounded_drift",
        ),
    ),
    Row(
        "ATK-GEL-01",
        (
            f"{G}::test_no_acceptance_without_an_allowed_class_and_a_visual_pass",
            f"{G}::test_semantic_mode_passes_only_with_measured_evidence",
            f"{G}::test_accepted_decision_requires_an_automated_class",
        ),
    ),
    Row(
        "ATK-GEL-02",
        (
            f"{M}::test_every_threshold_is_required",
            f"{C}::test_route_without_thresholds_is_refused_before_the_editor",
        ),
    ),
    Row("ATK-GEL-03", (f"{M}::test_non_finite_colour_difference_fails",)),
    # The verifier's global flag comes from assembled regions; assembly requires the
    # approved global region IDs and allow_global_edit (unchanged invariant).
    Row("ATK-GEL-04", (f"{S}::test_placement_and_global_require_exact_support_evidence",)),
    Row(
        "ATK-GEL-05",
        (
            f"{M}::test_settings_digest_changes_with_every_threshold",
            f"{G}::test_evidence_from_another_route_profile_fails",
            f"{P}::test_evidence_from_another_route_profile_fails_at_the_gate",
            f"{C}::test_route_profile_digest_binds_route_strategy_limits_and_thresholds",
        ),
    ),
    Row(
        "ATK-GEL-06",
        (
            f"{V}::test_tolerated_outside_change_never_certifies",
            f"{V}::test_legacy_modes_certify_only_measured_zero_outside_changes",
            f"{G}::test_pixel_exact_requires_the_measured_certified_class",
        ),
    ),
    Row(
        "ATK-GEL-07",
        (
            f"{V}::test_native_local_edit_inside_support_is_bounded_drift_verified",
            f"{V}::test_composite_final_with_a_clean_seam_is_certified",
            f"{V}::test_composite_final_ghost_seam_needs_review",
            f"{C}::test_composite_route_measures_the_final_and_binds_the_seam",
        ),
    ),
    Row(
        "ATK-NPD-01",
        (
            f"{M}::test_ciede2000_matches_sharma_reference_pairs",
            f"{M}::test_report_digest_is_pinned_across_platforms",
        ),
        "R-NUM-1",
    ),
    Row("ATK-NPD-02", (f"{M}::test_channel_difference_never_wraps_for_any_byte_pair",)),
    Row("ATK-NPD-03", (f"{M}::test_ciede2000_hue_wrap_keeps_neighbouring_hues_close",)),
    Row("ATK-NPD-04", (f"{M}::test_odd_canvases_measure_deterministically",)),
    Row(
        "ATK-NPD-05",
        (
            f"{M}::test_working_memory_budget_refuses_before_allocation",
            f"{M}::test_working_memory_stays_within_the_estimate",
            f"{V}::test_working_memory_budget_needs_review_without_evidence",
        ),
    ),
    Row(
        "ATK-CFG-01",
        (
            "test_config_preservation::test_a_mixed_strategy_ordered_chain_loads",
            "test_config_preservation::test_a_single_strategy_ordered_chain_still_loads",
            "test_candidate_mixed_strategy::"
            "test_composite_fallback_after_a_native_failure_is_reported_per_attempt",
        ),
    ),
    Row("ATK-CFG-02", (f"{F}::test_tracked_profiles_declare_the_preservation_mode",)),
    Row("ATK-CFG-03", (f"{M}::test_vacuous_or_out_of_range_thresholds_are_refused",)),
    Row(
        "ATK-CFG-04",
        (
            f"{F}::test_bounded_drift_mode_requires_thresholds_on_every_verified_route",
            f"{M}::test_every_threshold_is_required",
        ),
    ),
    Row(
        "ATK-CFG-05",
        (
            f"{M}::test_global_edit_colour_change_passes_structure_and_deletion_fails",
            f"{V}::test_global_edit_measures_whole_frame_structure",
        ),
    ),
    Row(
        "ATK-CDF-01",
        (
            f"{M}::test_stop_predicate_interrupts_component_labelling",
            f"{M}::test_any_non_false_stop_value_interrupts",
            f"{V}::test_stop_request_interrupts_the_measurement",
            f"{C}::test_cancellation_reaches_the_measurement_stop_control",
        ),
    ),
    Row("ATK-CDF-02", (f"{M}::test_flat_images_have_full_edge_agreement",)),
    Row(
        "ATK-CDF-03",
        (f"{V}::test_unexpected_measurement_error_fails_closed_with_a_complete_report",),
    ),
    Row("ATK-CDF-04", (f"{P}::test_interrupted_measurement_reports_why_it_stopped",)),
)

# Named residuals and the limit each test pins (details in the task handoff).
RESIDUALS = {
    "R-MBS-02": "texture swaps within the per-pixel tolerance pass",
    "R-MBS-04": "a stroke edit of about 4 pixels stays below every limit",
    "R-MBS-06": "1 px structures below the downsample scale leave no edge cell",
    "R-ICC-1": "identical non-sRGB profiles are measured as sRGB",
    "R-NUM-1": "a value within a few ulp of a 0.01 quantum may round differently",
}


def test_every_premortem_attack_has_exactly_one_row() -> None:
    catalogue = set(re.findall(r"ATK-[A-Z]+-\d+", PREMORTEM.read_text(encoding="utf-8")))
    attacks = [row.attack for row in TABLE]
    assert len(attacks) == len(set(attacks))
    assert set(attacks) == catalogue


def test_every_named_test_exists() -> None:
    defined: dict[str, set[str]] = {}
    for row in TABLE:
        assert row.tests, row.attack
        for target in row.tests:
            module, function = target.split("::")
            if module not in defined:
                tree = ast.parse((Path(__file__).parent / f"{module}.py").read_text("utf-8"))
                defined[module] = {
                    node.name
                    for node in tree.body
                    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
                }
            assert function in defined[module], target


def test_every_residual_is_named_and_pinned_by_a_limit_test() -> None:
    named = {row.residual for row in TABLE if row.residual is not None}
    assert named == set(RESIDUALS)
    for row in TABLE:
        if row.residual is not None and row.residual.startswith("R-MBS"):
            assert any("residual" in target for target in row.tests), row.attack

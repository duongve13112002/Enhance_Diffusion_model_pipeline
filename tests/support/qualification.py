"""Explicit test-owned qualification criteria; no live inference evidence."""

from image_correction.qualification_settings import QualificationCriteria, QualificationFixturePlan

TEST_FIXTURE_PLAN = QualificationFixturePlan.model_validate(
    {
        "max_concurrent_rounds": 8,
        "minimum_fraction_floor": 0.5,
        "minimum_ab_margin_floor": 0.2,
        "partial_margin_divisor": 4,
        "overflow_reference_side": 16,
        "geometry_probe_multiples": [[1, 1], [1, 2]],
        "non_multiple_probe_shortfall_pixels": 1,
        "uniform_probe_fill": [128, 128, 128],
        "cap_probe_fill": [96, 128, 160],
        "invalid_geometry_divisor": 2,
        "reference_case_id": "images-edit-reference-case",
        "allowed_transfers": ["color", "lighting", "material"],
        "do_not_transfer": ["identity", "new objects", "source layout"],
        "preservation_text": "Keep every part of the source outside the edited area unchanged.",
        "subject": "reference object",
        "role_description": "An operator reference image that supplies appearance cues.",
        "region_description": "The area the operator prompt edits.",
        "reference_variants": [
            {
                "label": label,
                "transpose": transpose,
                "role_description": f"Test-owned {label} derivation of the source supplies cues.",
                "subject": f"{label} source derivation",
            }
            for label, transpose in (
                ("mirror", "FLIP_LEFT_RIGHT"),
                ("flip", "FLIP_TOP_BOTTOM"),
                ("rotate", "ROTATE_180"),
            )
        ],
    }
)

TEST_QUALIFICATION = QualificationCriteria(
    vram_return_tolerance_mib=64,
    max_consecutive_missed_samples=0,
    empty_mask_max_mae=12.0,
    outside_mask_max_mae=12.0,
    edit_region_min_mae=0.5,
    fixture_plan=TEST_FIXTURE_PLAN,
)

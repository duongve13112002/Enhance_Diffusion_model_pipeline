"""Explicit test-owned qualification criteria; no live inference evidence."""

from image_correction.qualification_settings import QualificationCriteria

TEST_QUALIFICATION = QualificationCriteria(
    vram_return_tolerance_mib=64,
    empty_mask_max_mae=12.0,
    outside_mask_max_mae=12.0,
    edit_region_min_mae=0.5,
)

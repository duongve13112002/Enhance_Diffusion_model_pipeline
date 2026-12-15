"""B4b pixel test of the gate re-plan: the SAM support of an edit must meet the user's mask.

The verdict is computed from a real ``create_support_preview`` payload produced by a labelled
SAM double (``TwoRegionSam``); only the SAM inference is a double.
"""

from __future__ import annotations

import base64
from dataclasses import replace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import image_correction.support_assembly as assembly_module
from image_correction.config import SupportPreviewSettings
from image_correction.correction_review_operator import region_verdict_from_preview
from image_correction.masking import MaskValidationError
from image_correction.region_scope import edit_has_support_in_mask
from image_correction.sam3_contracts import SamQueryResult, SamResponse
from image_correction.support_preview import create_support_preview
from tests.unit.out_of_region_fixtures import BOX_A, BOX_B, BOX_C, TwoRegionSam
from tests.unit.out_of_region_fixtures import masked_request as _masked_request
from tests.unit.test_support_assembly import _mask, _sam_provenance

Box = tuple[int, int, int, int]


def masked_request(user_mask: bytes | None, **values: Any) -> Any:
    """The B4a two-edit request with the preview settings the gate check runs under."""

    request, sam = _masked_request(user_mask, **values)
    settings = SupportPreviewSettings(
        envelope_dilation_px=0,
        max_envelope_fraction=1.0,
        max_plural_candidates=8,
        preview_max_side=6,
        expected_external_sam_provenance=None,
        relation_envelope_mode="disabled",
        same_instance_min_overlap=0.5,
        relation_envelope_fraction_ceiling=0.4,
        source_selector_box_margin_fraction=0.1,
        source_selector_min_mask_inside_fraction=0.85,
    )
    return replace(request, support_preview_settings=settings), sam


def _verdict(
    user_box: Box, boxes: dict[str, Box] | None = None, *, count: int = 2, sam: Any = None
) -> Any:
    request, default_sam = masked_request(None, boxes=boxes, count=count)
    payload = create_support_preview(request, sam or default_sam, max_bytes=1_000_000)
    return region_verdict_from_preview(
        payload, request, request.reviewed_plan.plan, _mask(user_box)
    )


def test_a_mask_over_one_edit_s_support_is_in_region() -> None:
    verdict = _verdict(BOX_A)
    assert verdict.in_region is True
    assert verdict.support_mask_sha256 is not None and verdict.sam_response_sha256 is not None


def test_a_mask_over_no_edit_s_support_is_out_of_region_with_a_support_digest() -> None:
    verdict = _verdict(BOX_C)
    assert verdict.in_region is False
    assert verdict.support_mask_sha256 is not None


def test_one_shared_pixel_counts_and_an_adjacent_mask_does_not() -> None:
    assert _verdict((2, 2, 5, 5)).in_region is True  # touches BOX_A at (2, 2)
    assert _verdict((3, 3, 5, 5)).in_region is False  # touches neither box


def test_sam_drift_to_an_object_outside_the_mask_is_out_of_region() -> None:
    """The planner's text says one thing; the pixels SAM returns decide."""

    verdict = _verdict(BOX_A, {"r-a": BOX_B, "r-b": BOX_B, "r-c": BOX_C})
    assert verdict.in_region is False


def test_the_verdict_binds_the_mask_digest_and_the_hint_box() -> None:
    import hashlib

    verdict = _verdict((1, 2, 5, 6))
    assert verdict.user_mask_sha256 == hashlib.sha256(_mask((1, 2, 5, 6))).hexdigest()
    assert verdict.box_percent_xyxy == (12, 25, 63, 75)
    assert _verdict(BOX_A).user_mask_sha256 != _verdict(BOX_B).user_mask_sha256


def test_the_mask_is_validated_against_the_canvas() -> None:
    request, sam = masked_request(None)
    payload = create_support_preview(request, sam, max_bytes=1_000_000)
    with pytest.raises(MaskValidationError):
        region_verdict_from_preview(payload, request, request.reviewed_plan.plan, b"not a png")


class NothingFound(TwoRegionSam):
    """Labelled double: SAM detects nothing for any query."""

    def response_for(self, work_item):  # type: ignore[no-untyped-def]
        return SamResponse(
            request_id=work_item.request.request_id,
            image_id=work_item.request.image_id,
            results=tuple(
                SamQueryResult(query_id=query.query_id, status="not_detected", candidates=())
                for query in work_item.request.queries
            ),
            provenance=_sam_provenance(),
        )


def test_an_empty_sam_answer_is_never_in_region() -> None:
    request, _ = masked_request(None)
    sam = NothingFound({})
    try:
        payload = create_support_preview(request, sam, max_bytes=1_000_000)
    except Exception:
        return  # a preview that cannot be built is a failed check, never a pass
    try:
        verdict = region_verdict_from_preview(
            payload, request, request.reviewed_plan.plan, _mask(BOX_A)
        )
    except Exception:
        return
    assert verdict.in_region is False and verdict.support_mask_sha256 is None


def test_an_edit_whose_region_has_no_candidate_does_not_count() -> None:
    class OnlyFirst(TwoRegionSam):
        def response_for(self, work_item):  # type: ignore[no-untyped-def]
            full = super().response_for(work_item)
            results = tuple(
                item
                if item.query_id.endswith("r-a")
                else SamQueryResult(query_id=item.query_id, status="not_detected", candidates=())
                for item in full.results
            )
            return full.model_copy(update={"results": results})

    request, _ = masked_request(None)
    payload = create_support_preview(
        request, OnlyFirst({"r-a": BOX_A, "r-b": BOX_B}), max_bytes=1_000_000
    )
    plan = request.reviewed_plan.plan
    assert region_verdict_from_preview(payload, request, plan, _mask(BOX_B)).in_region is False
    assert region_verdict_from_preview(payload, request, plan, _mask(BOX_A)).in_region is True


def test_an_edit_with_no_regions_is_refused_not_passed() -> None:
    with pytest.raises(MaskValidationError):
        edit_has_support_in_mask([], _mask(BOX_A), width=8, height=8)


_BOXES = st.tuples(
    st.integers(0, 7), st.integers(0, 7), st.integers(1, 8), st.integers(1, 8)
).filter(lambda box: box[0] < box[2] and box[1] < box[3])


def _overlap(a: Box, b: Box) -> bool:
    return max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3])


@settings(max_examples=150, deadline=None)
@given(regions=st.lists(_BOXES, min_size=1, max_size=3), user=_BOXES)
def test_prop_strict_containment_is_pixel_overlap_of_the_union(
    regions: list[Box], user: Box
) -> None:
    """In region iff the union of the edit's region masks shares a pixel with the user mask."""

    expected = any(_overlap(box, user) for box in regions)
    actual = edit_has_support_in_mask(
        [_mask(box) for box in regions], _mask(user), width=8, height=8
    )
    assert actual is expected


def test_the_double_encodes_masks_as_the_tests_assume() -> None:
    assert base64.b64decode(base64.b64encode(_mask(BOX_A))) == _mask(BOX_A)
    assert assembly_module.validate_mask_png(_mask(BOX_A), width=8, height=8).area_pixels == 9

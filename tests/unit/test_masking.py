"""CPU geometry and mask tests for source-canvas edit support."""

from __future__ import annotations

import pytest
from PIL import Image, ImageDraw

from image_correction.masking import (
    MaskCandidate,
    MaskValidationError,
    PlacementGuide,
    build_edit_support,
    combine_masks,
    encode_binary_mask,
    intersect_masks,
    masks_overlap,
    normalized_box_to_pixels,
    select_candidate_masks,
    validate_mask_png,
)
from image_correction.sam3_contracts import NormalizedBox


def mask(width: int, height: int, box: tuple[int, int, int, int]) -> bytes:
    image = Image.new("L", (width, height), 0)
    ImageDraw.Draw(image).rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=255)
    return encode_binary_mask(image)


def test_normalized_box_preserves_non_square_edge_coverage() -> None:
    pixels = normalized_box_to_pixels(
        NormalizedBox(x0=0.0, y0=0.25, x1=1.0, y1=0.75),
        640,
        320,
    )
    assert pixels.model_dump() == {"x0": 0, "y0": 80, "x1": 640, "y1": 240}


def test_binary_mask_validation_union_intersection_and_overlap() -> None:
    left = mask(8, 4, (0, 0, 4, 4))
    right = mask(8, 4, (3, 1, 8, 4))
    validated = validate_mask_png(left, width=8, height=4)
    union = combine_masks((left, right), width=8, height=4)
    intersection = combine_masks((left, right), width=8, height=4, operation="intersection")

    assert validated.area_pixels == 16
    assert union.area_pixels == 28
    assert intersection.area_pixels == 3
    assert masks_overlap(left, right, width=8, height=4)


def test_mask_rejects_wrong_canvas_empty_and_non_binary() -> None:
    valid = mask(4, 4, (0, 0, 1, 1))
    with pytest.raises(MaskValidationError, match="canvas"):
        validate_mask_png(valid, width=5, height=4)
    with pytest.raises(MaskValidationError, match="selected"):
        validate_mask_png(encode_binary_mask(Image.new("L", (4, 4), 0)), width=4, height=4)
    with pytest.raises(MaskValidationError, match="binary"):
        encode_binary_mask(Image.new("L", (4, 4), 128))


def test_disjoint_intersection_is_explicitly_empty_without_exception_matching() -> None:
    left = mask(8, 4, (0, 0, 2, 4))
    right = mask(8, 4, (6, 0, 8, 4))

    assert intersect_masks((left, right), width=8, height=4) is None
    assert not masks_overlap(left, right, width=8, height=4)


def test_all_selection_unions_every_bounded_candidate_on_non_square_canvas() -> None:
    selected = select_candidate_masks(
        (
            MaskCandidate("left", mask(9, 5, (0, 0, 3, 5))),
            MaskCandidate("right", mask(9, 5, (7, 1, 9, 5))),
        ),
        selection="all",
        width=9,
        height=5,
    )

    assert selected.status == "ready"
    assert selected.candidate_ids == ("left", "right")
    assert selected.mask is not None
    assert selected.mask.area_pixels == 23
    assert selected.mask.box.model_dump() == {"x0": 0, "y0": 0, "x1": 9, "y1": 5}


def test_one_selection_requires_exactly_one_trusted_candidate() -> None:
    candidates = (
        MaskCandidate("one", mask(6, 4, (0, 0, 2, 4)), trusted=True),
        MaskCandidate("two", mask(6, 4, (3, 0, 5, 4)), trusted=True),
    )

    ambiguous = select_candidate_masks(candidates, selection="one", width=6, height=4)
    none_trusted = select_candidate_masks(
        (MaskCandidate("one", mask(6, 4, (0, 0, 2, 4))),),
        selection="one",
        width=6,
        height=4,
    )
    selected = select_candidate_masks(
        (
            MaskCandidate("one", mask(6, 4, (0, 0, 2, 4)), trusted=True),
            MaskCandidate("two", mask(6, 4, (3, 0, 5, 4))),
        ),
        selection="one",
        width=6,
        height=4,
    )

    assert ambiguous.status == "review_required"
    assert ambiguous.reason == "ambiguous_trusted_candidates"
    assert none_trusted.status == "review_required"
    assert none_trusted.mask is None
    assert selected.status == "ready"
    assert selected.candidate_ids == ("one",)


def test_visible_support_optionally_intersects_a_host_without_expansion() -> None:
    selection = select_candidate_masks(
        (MaskCandidate("shirt", mask(8, 6, (1, 1, 7, 5)), trusted=True),),
        selection="one",
        width=8,
        height=6,
    )
    supported = build_edit_support(
        selection,
        width=8,
        height=6,
        host_mask=mask(8, 6, (4, 0, 8, 6)),
    )
    empty = build_edit_support(
        selection,
        width=8,
        height=6,
        host_mask=mask(8, 6, (0, 0, 1, 6)),
    )

    assert supported.status == "ready"
    assert supported.source == "visible"
    assert supported.mask is not None
    assert supported.mask.area_pixels == 12
    assert empty.status == "review_required"
    assert empty.reason == "empty_host_intersection"
    assert empty.mask is None


def test_absent_object_uses_only_trusted_placement_or_explicit_global_permission() -> None:
    absent = select_candidate_masks((), selection="all", width=10, height=6)
    placement = build_edit_support(
        absent,
        width=10,
        height=6,
        placement=PlacementGuide(
            NormalizedBox(x0=0.1, y0=0.25, x1=0.6, y1=1.0),
            trusted=True,
        ),
    )
    untrusted = build_edit_support(
        absent,
        width=10,
        height=6,
        placement=PlacementGuide(
            NormalizedBox(x0=0.1, y0=0.25, x1=0.6, y1=1.0),
            trusted=False,
        ),
    )
    global_support = build_edit_support(absent, width=10, height=6, allow_global=True)
    denied = build_edit_support(absent, width=10, height=6)

    assert placement.status == "ready"
    assert placement.source == "placement"
    assert placement.mask is not None
    assert placement.mask.box.model_dump() == {"x0": 1, "y0": 1, "x1": 6, "y1": 6}
    assert untrusted.status == "review_required"
    assert untrusted.reason == "untrusted_placement"
    assert global_support.status == "ready"
    assert global_support.source == "global"
    assert global_support.mask is not None
    assert global_support.mask.area_pixels == 60
    assert denied.status == "review_required"
    assert denied.reason == "no_visible_support"


def test_ambiguous_visible_candidates_cannot_be_reclassified_as_absent() -> None:
    ambiguous = select_candidate_masks(
        (
            MaskCandidate("one", mask(6, 4, (0, 0, 2, 4)), trusted=True),
            MaskCandidate("two", mask(6, 4, (3, 0, 5, 4)), trusted=True),
        ),
        selection="one",
        width=6,
        height=4,
    )

    support = build_edit_support(ambiguous, width=6, height=4, allow_global=True)

    assert support.status == "review_required"
    assert support.reason == "ambiguous_visible_candidates"
    assert support.mask is None


def test_protected_overlap_returns_conflict_without_an_editable_mask() -> None:
    selection = select_candidate_masks(
        (MaskCandidate("coat", mask(8, 5, (1, 1, 6, 4)), trusted=True),),
        selection="one",
        width=8,
        height=5,
    )

    result = build_edit_support(
        selection,
        width=8,
        height=5,
        protected_mask=mask(8, 5, (5, 0, 8, 5)),
    )

    assert result.status == "conflict"
    assert result.reason == "protected_overlap"
    assert result.mask is None

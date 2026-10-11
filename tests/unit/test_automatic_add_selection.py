"""R-193/R-194/R-195 automatic ADD selection: geometry, count binding and refusals.

Fixtures are the labelled CPU placement doubles of the F4 suite; nothing here is live VLM
or editor evidence.
"""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.automatic_placement import (
    AUTOMATIC_ADD_REASONS,
    REASON_AREA_OUT_OF_RANGE,
    REASON_ASPECT_OUT_OF_RANGE,
    REASON_BOXES_OVERLAP,
    REASON_COUNT_ABOVE_CAP,
    REASON_COUNT_MISMATCH,
    REASON_COUNT_UNQUANTIFIED,
    REASON_OUT_OF_HOST_OR_REGION,
    REASON_OUT_OF_IMAGE,
    REASON_PROTECTED_OVERLAP,
    AutomaticPlacementError,
    check_selection,
    derive_selection,
    planning_inputs,
    protected_mask_pngs,
)
from image_correction.config import AutomaticAddSettings
from image_correction.contracts import ImageSize
from tests.unit.reviewed_placement_fixtures import TEST_GUARD, PlacementFixture, placement_fixture

LIMITS = AutomaticAddSettings(
    enabled=True,
    max_placements=3,
    min_area_fraction=0.002,
    max_area_fraction=0.25,
    min_aspect=0.25,
    max_aspect=4.0,
    review_page_enabled=True,
    review_page_name="add-review.html",
)
Box = tuple[int, int, int, int]


def limits(**override: Any) -> AutomaticAddSettings:
    return LIMITS.model_copy(update=override)


def reason_of(call: Any) -> str:
    with pytest.raises(AutomaticPlacementError) as caught:
        call()
    assert caught.value.reason_code in AUTOMATIC_ADD_REASONS
    return caught.value.reason_code


def derive(
    fx: PlacementFixture,
    *,
    automatic: AutomaticAddSettings = LIMITS,
    size: ImageSize | None = None,
    requirement_text: str | None = None,
):
    ledger, evidence, stopped = planning_inputs(fx.stopped_evidence_bytes)
    request = fx.proposal.parent_request
    if size is not None:
        request = request.model_copy(update={"source_size": size})
    return derive_selection(
        request=request,
        ledger=ledger,
        evidence=evidence,
        stopped_plan_sha256=stopped,
        planning=fx.proposal.placement_settings,
        guard=TEST_GUARD,
        limits=automatic,
    )


def check(boxes: tuple[Box, ...], *, width: int = 100, height: int = 100, **kwargs: Any) -> None:
    arguments: dict[str, Any] = {
        "expected_count": len(boxes),
        "limits": LIMITS,
        "protected_boxes": (),
        "plan_region_boxes": boxes,
    }
    arguments.update(kwargs)
    check_selection(boxes, width=width, height=height, **arguments)


def test_hosted_single_placement_is_derived_from_stored_evidence() -> None:
    derived = derive(placement_fixture("A3"))
    assert derived.boxes == ((250, 250, 750, 750),)
    assert derived.expected_count == 1


def test_counted_plural_request_derives_exactly_the_requested_number() -> None:
    derived = derive(placement_fixture("C05"))
    assert len(derived.boxes) == derived.expected_count == 3


def test_count_cap_override_refuses_a_lower_cap() -> None:
    fx = placement_fixture("C05")
    assert reason_of(lambda: derive(fx, automatic=limits(max_placements=2))) == (
        REASON_COUNT_ABOVE_CAP
    )


def test_count_cap_override_accepts_a_higher_cap_than_the_profile() -> None:
    fx = placement_fixture("C05")
    assert len(derive(fx, automatic=limits(max_placements=5)).boxes) == 3


def test_area_fraction_override_changes_the_outcome() -> None:
    fx = placement_fixture("C02")
    assert derive(fx).boxes
    assert reason_of(lambda: derive(fx, automatic=limits(min_area_fraction=0.05))) == (
        REASON_AREA_OUT_OF_RANGE
    )
    assert reason_of(lambda: derive(fx, automatic=limits(max_area_fraction=0.005))) == (
        REASON_AREA_OUT_OF_RANGE
    )


def test_aspect_uses_pixels_not_normalized_units() -> None:
    # (0,0,250,500) is square-ish in normalized units, 4:1 wide in a 2000x500 image.
    box: Box = (0, 0, 250, 500)
    check((box,), width=500, height=500, limits=limits(max_aspect=1.5))
    assert reason_of(
        lambda: check((box,), width=2000, height=500, limits=limits(max_aspect=1.5))
    ) == (REASON_ASPECT_OUT_OF_RANGE)


def test_portrait_and_landscape_sizes_are_not_swapped() -> None:
    box: Box = (0, 0, 250, 500)
    strict = limits(min_aspect=0.9, max_aspect=1.2)
    check((box,), width=1000, height=500, limits=strict)
    assert reason_of(lambda: check((box,), width=500, height=1000, limits=strict)) == (
        REASON_ASPECT_OUT_OF_RANGE
    )


def test_aspect_override_lower_bound() -> None:
    box: Box = (0, 0, 100, 400)
    assert reason_of(lambda: check((box,), limits=limits(min_aspect=0.5))) == (
        REASON_ASPECT_OUT_OF_RANGE
    )
    check((box,), limits=limits(min_aspect=0.2))


def test_identical_boxes_are_refused() -> None:
    box: Box = (100, 100, 300, 300)
    assert reason_of(lambda: check((box, box))) == REASON_BOXES_OVERLAP


def test_overlapping_boxes_are_refused() -> None:
    assert reason_of(lambda: check(((100, 100, 300, 300), (250, 250, 450, 450)))) == (
        REASON_BOXES_OVERLAP
    )


def test_touching_boxes_do_not_overlap() -> None:
    check(((100, 100, 300, 300), (300, 100, 500, 300)))


def test_protected_overlap_of_any_pixel_is_refused() -> None:
    keep = ((0.2, 0.2, 0.4, 0.4),)
    assert reason_of(lambda: check(((350, 350, 550, 550),), protected_boxes=keep)) == (
        REASON_PROTECTED_OVERLAP
    )


def test_protected_edge_touch_is_allowed() -> None:
    check(((400, 100, 600, 300),), protected_boxes=((0.2, 0.1, 0.4, 0.3),))


def test_protected_overlap_is_decided_in_pixels_after_outward_rounding() -> None:
    # The boxes are disjoint on the wire grid, yet outward rounding shares a pixel in 10x10.
    keep = ((0.2, 0.2, 0.401, 0.4),)
    assert reason_of(
        lambda: check(((402, 100, 600, 500),), protected_boxes=keep, width=10, height=10)
    ) == (REASON_PROTECTED_OVERLAP)


@pytest.mark.parametrize(
    "box", [(-1, 0, 100, 100), (0, 0, 1001, 100), (500, 0, 500, 100), (600, 0, 100, 100)]
)
def test_boxes_outside_the_image_or_degenerate_are_refused(box: Box) -> None:
    assert reason_of(lambda: check((box,))) == REASON_OUT_OF_IMAGE


def test_boxes_must_equal_the_planned_region_boxes() -> None:
    assert reason_of(
        lambda: check(((100, 100, 300, 300),), plan_region_boxes=((100, 100, 301, 300),))
    ) == (REASON_OUT_OF_HOST_OR_REGION)


@pytest.mark.parametrize("expected", [0, 1, 3])
def test_count_must_equal_the_expected_number(expected: int) -> None:
    boxes = ((100, 100, 300, 300), (400, 100, 600, 300))
    assert reason_of(lambda: check(boxes, expected_count=expected)) == REASON_COUNT_MISMATCH


def test_count_above_the_cap_is_a_distinct_reason() -> None:
    boxes = tuple((i * 200, 0, i * 200 + 100, 100) for i in range(4))
    assert reason_of(lambda: check(boxes)) == REASON_COUNT_ABOVE_CAP


def test_bool_count_is_refused() -> None:
    assert reason_of(lambda: check(((100, 100, 300, 300),), expected_count=True)) == (
        REASON_COUNT_MISMATCH
    )


def test_mask_is_rasterized_at_the_source_size_of_a_non_square_image() -> None:
    from io import BytesIO

    from PIL import Image

    (png,) = protected_mask_pngs(((0.0, 0.0, 0.5, 0.5),), width=40, height=20)
    with Image.open(BytesIO(png)) as image:
        assert image.size == (40, 20)
        assert image.getpixel((5, 5)) != 0
        assert image.getpixel((35, 15)) == 0


def test_non_square_source_size_changes_the_aspect_verdict() -> None:
    fx = placement_fixture("A3")
    assert derive(fx, size=ImageSize(width=8, height=8)).boxes
    assert reason_of(
        lambda: derive(fx, size=ImageSize(width=64, height=8), automatic=limits(max_aspect=1.5))
    ) == (REASON_ASPECT_OUT_OF_RANGE)


def test_ordinal_request_is_terminal_not_guessed() -> None:
    fx = placement_fixture("A3")
    ledger, evidence, stopped = planning_inputs(fx.stopped_evidence_bytes)
    reply = dict(evidence.reply_payload)
    changed = ledger.model_copy(
        update={
            "requirements": (ledger.requirements[0].model_copy(update={"text": "a second hat"}),)
        }
    )
    assert reason_of(
        lambda: derive_selection(
            request=fx.proposal.parent_request,
            ledger=changed,
            evidence=evidence,
            stopped_plan_sha256=stopped,
            planning=fx.proposal.placement_settings,
            guard=TEST_GUARD,
            limits=LIMITS,
        )
    ) in {REASON_COUNT_UNQUANTIFIED, "automatic_add_proposal_invalid"}
    assert reply


def test_two_mugs_with_one_visible_adds_one_and_two_visible_is_refused() -> None:
    from dataclasses import replace

    from image_correction.observation_audit import (
        parse_placement_reply,
        placement_proposal_groups,
        validate_placement,
    )
    from tests.unit import test_missing_object_placement as c2

    ledger = c2.make_ledger("two mugs", [("entity", "two mugs")], max_excerpt_units=16)
    limits_c2 = replace(c2.LIMITS, max_placements_per_audit=1, max_added_instances=3)
    policy = c2.approved(placement_approval="review_required")
    groups = placement_proposal_groups(
        ledger=ledger,
        verdicts=c2.verdicts(c2.MISSING),
        proposals={0: c2.add("mugs")},
        policy=policy,
        limits=limits_c2,
    )
    (group,) = groups.groups
    assert group.required_total == 2
    base = {
        "object": "mugs",
        "required_total": 2,
        "scene_objects": [],
        "status": "proposed",
    }
    one_visible = {
        **base,
        "visible_count": 1,
        "existing_boxes": [[0, 0, 200, 200]],
        "new_boxes": [[400, 400, 600, 600]],
    }
    reply = parse_placement_reply(ledger, group, limits_c2, one_visible)
    assert validate_placement(ledger, group, reply, limits_c2).code is None
    two_visible = {
        **base,
        "visible_count": 2,
        "existing_boxes": [[0, 0, 200, 200], [200, 0, 400, 200]],
        "new_boxes": [[400, 400, 600, 600]],
    }
    reply = parse_placement_reply(ledger, group, limits_c2, two_visible)
    assert validate_placement(ledger, group, reply, limits_c2).code is not None


@pytest.mark.parametrize(
    ("text", "target"),
    [("apples", "apples"), ("mugs", "mugs"), ("children", "children")],
)
def test_unquantified_plural_is_terminal(text: str, target: str) -> None:
    from image_correction.automatic_placement import _is_unquantified_plural
    from image_correction.observation_audit import PlacementGroup
    from tests.unit import test_missing_object_placement as c2

    ledger = c2.make_ledger(text, [("entity", text)], max_excerpt_units=16)
    group = PlacementGroup(
        slot=0, target=target, indices=(0,), keep_indices=(), forbidden_indices=()
    )
    assert _is_unquantified_plural(ledger, group)


@pytest.mark.parametrize(
    ("text", "target"),
    [
        ("3 apples", "apples"),
        ("two mugs", "mugs"),
        ("a mug", "mug"),
        ("a bus", "bus"),
        ("a glass", "glass"),
        ("one apples", "apples"),
    ],
)
def test_quantified_or_singular_requests_are_not_plural_holes(text: str, target: str) -> None:
    from image_correction.automatic_placement import _is_unquantified_plural
    from image_correction.observation_audit import PlacementGroup
    from tests.unit import test_missing_object_placement as c2

    ledger = c2.make_ledger(text, [("entity", text)], max_excerpt_units=16)
    group = PlacementGroup(
        slot=0, target=target, indices=(0,), keep_indices=(), forbidden_indices=()
    )
    assert not _is_unquantified_plural(ledger, group)


_COORD = st.integers(min_value=0, max_value=1000)
_BOX = st.tuples(_COORD, _COORD, _COORD, _COORD)


@given(st.lists(_BOX, min_size=1, max_size=4))
def test_accepted_selections_are_pairwise_disjoint_in_pixels_property(
    boxes: list[Box],
) -> None:
    from image_correction.automatic_placement import _pixel_box, _rectangles_intersect

    selection = tuple(boxes)
    try:
        check(selection, width=37, height=53, limits=limits(min_area_fraction=0.0001))
    except AutomaticPlacementError as error:
        assert error.reason_code in AUTOMATIC_ADD_REASONS
        return
    pixels = [_pixel_box(box, 37, 53) for box in selection]
    for i, left in enumerate(pixels):
        assert left[0] < left[2] and left[1] < left[3]
        assert left[0] >= 0 and left[2] <= 37 and left[1] >= 0 and left[3] <= 53
        for right in pixels[i + 1 :]:
            assert not _rectangles_intersect(left, right)


@given(st.integers(min_value=-3, max_value=6), st.integers(min_value=0, max_value=6))
def test_count_binding_property(expected: int, supplied: int) -> None:
    boxes = tuple((i * 120, 0, i * 120 + 100, 100) for i in range(supplied))
    if supplied == 0:
        boxes = ()
    try:
        check(boxes, expected_count=expected, plan_region_boxes=boxes)
    except AutomaticPlacementError as error:
        assert error.reason_code in AUTOMATIC_ADD_REASONS
        return
    assert len(boxes) == expected
    assert 1 <= expected <= LIMITS.max_placements

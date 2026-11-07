"""R-193/R-194/R-195 automatic ADD selection: geometry, count binding and refusals.

Fixtures are the labelled CPU placement doubles of the F4 suite; nothing here is live VLM
or editor evidence.
"""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.automatic_placement import (
    AUTOMATIC_ADD_REASONS,
    REASON_AREA_OUT_OF_RANGE,
    REASON_ASPECT_OUT_OF_RANGE,
    REASON_BOXES_OVERLAP,
    REASON_COUNT_MISMATCH,
    REASON_NOTHING_TO_ADD,
    REASON_ORDINAL_COUNT_MISMATCH,
    REASON_OUT_OF_HOST_OR_REGION,
    REASON_OUT_OF_IMAGE,
    REASON_PROPOSAL_INVALID,
    REASON_PROTECTED_OVERLAP,
    REASON_REPLY_BOUNDS,
    AutomaticPlacementError,
    check_selection,
    derive_selection,
    planning_inputs,
    protected_mask_pngs,
)
from image_correction.config import (
    AutomaticAddSettings,
    PostEditVerificationSettings,
    PostEditVerifier,
)
from image_correction.contracts import ImageSize
from tests.unit import test_missing_object_placement as c2
from tests.unit.reviewed_placement_fixtures import TEST_GUARD, PlacementFixture, placement_fixture

LIMITS = AutomaticAddSettings(
    enabled=True,
    min_area_fraction=0.002,
    max_area_fraction=0.25,
    min_aspect=0.25,
    max_aspect=4.0,
    ordinal_requests=True,
    multi_kind_mode="one_pass",
    review_page_enabled=True,
    review_page_name="add-review.html",
    # R-255: the placement keys are declared (the boxes path of the committed profiles).
    placement_mode="boxes",
    placement_fallback="primary_only",
    placement_mode_by_route={},
    editor_placed=None,
    # Decision 502: the independent post-edit verifier list (not read by selection).
    post_edit_verification=PostEditVerificationSettings(
        pass_policy="independent",
        verifiers=(PostEditVerifier(provider_id="claude", model_id="claude-haiku-5-5"),),
        not_applicable_kinds=("global",),
    ),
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


def test_counted_request_is_not_bounded_by_any_configured_count() -> None:
    # R-195: no setting limits how many objects the user may ask for.
    assert "max_placements" not in AutomaticAddSettings.model_fields
    fx = placement_fixture("C05")
    assert len(derive(fx).boxes) == 3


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


def test_a_count_the_user_asked_for_is_never_refused_for_its_size() -> None:
    boxes = tuple((i * 200, 0, i * 200 + 100, 100) for i in range(4))
    check(boxes, width=1000, height=1000)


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


def test_two_mugs_with_one_visible_adds_one_and_two_visible_is_refused() -> None:
    from dataclasses import replace

    from image_correction.observation_audit import (
        parse_placement_reply,
        placement_proposal_groups,
        validate_placement,
    )

    ledger = c2.make_ledger("2 mugs", [("entity", "2 mugs")], max_excerpt_units=16)
    limits_c2 = replace(c2.LIMITS, max_placements_per_audit=1)
    policy = c2.approved(placement_approval="review_required")
    groups = placement_proposal_groups(
        ledger=ledger,
        verdicts=c2.verdicts(c2.MISSING),
        proposals={0: c2.add("mugs")},
        policy=policy,
        limits=limits_c2,
    )
    (group,) = groups.groups
    base = {
        "object": "mugs",
        "count_form": "total",
        "count_value": 2,
        "count_span": "2 mugs",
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
    decision = validate_placement(ledger, group, reply, limits_c2, original_prompt="2 mugs")
    assert decision.code is None
    two_visible = {
        **base,
        "visible_count": 2,
        "existing_boxes": [[0, 0, 200, 200], [200, 0, 400, 200]],
        "new_boxes": [[400, 400, 600, 600]],
    }
    reply = parse_placement_reply(ledger, group, limits_c2, two_visible)
    decision = validate_placement(ledger, group, reply, limits_c2, original_prompt="2 mugs")
    assert decision.code is not None


def derive_fixture(fx: PlacementFixture, *, reply: dict[str, Any] | None = None, **kwargs: Any):
    """``derive`` over a fixture whose stored reply payload is replaced (labelled double)."""

    ledger, evidence, stopped = planning_inputs(fx.stopped_evidence_bytes)
    if reply is not None:
        evidence = evidence.model_copy(update={"reply_payload": reply})
    return derive_selection(
        request=fx.proposal.parent_request,
        ledger=ledger,
        evidence=evidence,
        stopped_plan_sha256=stopped,
        planning=fx.proposal.placement_settings,
        guard=TEST_GUARD,
        limits=kwargs.get("automatic", LIMITS),
    )


def ordinal_reply(fx: PlacementFixture, visible: int) -> dict[str, Any]:
    _, evidence, _ = planning_inputs(fx.stopped_evidence_bytes)
    reply = dict(evidence.reply_payload)
    reply["visible_count"] = visible
    reply["existing_boxes"] = [[i * 80, 0, i * 80 + 70, 70] for i in range(visible)]
    return reply


@pytest.mark.parametrize(("text", "target"), [("a hat", "hat"), ("an apple", "apple")])
def test_a_read_singular_establishes_one(text: str, target: str) -> None:
    derived = derive(placement_fixture("A3", text=text, target=target))
    assert derived.expected_count == 1


def test_ordinal_flag_off_refuses_an_ordinal_reading() -> None:
    fx = placement_fixture("ORD", ordinal=2)
    assert derive(fx).expected_count == 1
    # The reply schema offers no ordinal form then, so the stored reply no longer parses.
    assert reason_of(lambda: derive(fx, automatic=limits(ordinal_requests=False))) == (
        REASON_PROPOSAL_INVALID
    )


# F2: "add a second mug" means final total n: n - 1 visible, exactly one placement.
def test_ordinal_with_one_visible_places_exactly_one() -> None:
    derived = derive(placement_fixture("ORD", ordinal=2))
    assert derived.expected_count == 1
    assert len(derived.boxes) == 1


def test_ordinal_with_two_visible_is_terminal_with_a_specific_reason() -> None:
    fx = placement_fixture("ORD", ordinal=2)
    reply = ordinal_reply(fx, visible=2)
    assert reason_of(lambda: derive_fixture(fx, reply=reply)) == REASON_NOTHING_TO_ADD


def test_ordinal_with_zero_visible_is_terminal_with_a_specific_reason() -> None:
    fx = placement_fixture("ORD", ordinal=2)
    reply = ordinal_reply(fx, visible=0)
    assert reason_of(lambda: derive_fixture(fx, reply=reply)) == REASON_ORDINAL_COUNT_MISMATCH


@pytest.mark.parametrize("n", [4, 9, 12])
def test_ordinal_always_places_exactly_one(n: int) -> None:
    # An ordinal places one object whatever its number (PM decision, N1; R-195).
    derived = derive(placement_fixture("ORD", ordinal=n))
    assert derived.expected_count == len(derived.boxes) == 1


@settings(max_examples=30, deadline=None)
@given(st.integers(min_value=2, max_value=12), st.integers(min_value=0, max_value=12))
def test_ordinal_places_one_only_with_exactly_n_minus_one_visible_property(
    n: int, visible: int
) -> None:
    fx = placement_fixture("ORD", ordinal=n)
    reply = ordinal_reply(fx, visible=visible)
    try:
        derived = derive_fixture(fx, reply=reply)
    except AutomaticPlacementError as error:
        assert visible != n - 1
        assert error.reason_code in AUTOMATIC_ADD_REASONS
        return
    assert visible == n - 1
    assert derived.expected_count == len(derived.boxes) == 1


def test_ordinal_planner_stage_mismatch_maps_to_the_ordinal_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from image_correction import automatic_placement
    from image_correction.language_fields import CountReading

    ledger = c2.make_ledger("a second mug", [("entity", "a second mug")], max_excerpt_units=16)
    code = ("placement_count_inconsistent",)
    carried = {"q1": CountReading("ordinal", 2, None, "item", True)}
    monkeypatch.setattr(automatic_placement, "ledger_count_readings", lambda _ledger: carried)
    assert automatic_placement.automatic_reason_for_codes(code, ledger) == (
        REASON_ORDINAL_COUNT_MISMATCH
    )
    plain = {"q1": CountReading("total", 2, None, "item", True)}
    monkeypatch.setattr(automatic_placement, "ledger_count_readings", lambda _ledger: plain)
    assert automatic_placement.automatic_reason_for_codes(code, ledger) == REASON_COUNT_MISMATCH


def test_ordinal_requests_flag_reaches_only_the_automatic_planner_limits() -> None:
    from image_correction.automatic_placement import placement_limits

    planning = placement_fixture("ORD", ordinal=2).proposal.placement_settings
    assert placement_limits(planning, TEST_GUARD).ordinal_requests is False
    assert placement_limits(planning, TEST_GUARD, ordinal_requests=True).ordinal_requests is True


# F3: an empty placement-region set is a proposal failure, never an escaping StopIteration.
def test_plan_without_placement_regions_is_a_proposal_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from image_correction import automatic_placement

    empty = SimpleNamespace(edits=(object(),), regions=())
    monkeypatch.setattr(
        automatic_placement.PlacementPlanData, "validate_payload", lambda *a, **k: empty
    )
    assert reason_of(lambda: derive(placement_fixture("A3"))) == REASON_PROPOSAL_INVALID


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
    assert expected >= 1


def test_the_human_f4_path_never_accepts_an_ordinal_reading() -> None:
    from image_correction.reviewed_placement import proposal_limits, revalidate_proposal

    proposal = placement_fixture("ORD", ordinal=2).proposal
    assert proposal_limits(proposal).ordinal_requests is False
    with pytest.raises(ValueError, match="count_form"):
        revalidate_proposal(proposal)


def test_planner_limits_follow_the_enabled_automatic_profile() -> None:
    from types import SimpleNamespace

    from image_correction.requirement_runtime import _ordinal_requests_enabled

    def resolved(automatic: Any) -> Any:
        review = SimpleNamespace(automatic_add=automatic)
        return SimpleNamespace(settings=SimpleNamespace(correction=SimpleNamespace(review=review)))

    assert _ordinal_requests_enabled(resolved(LIMITS)) is True
    assert _ordinal_requests_enabled(resolved(limits(ordinal_requests=False))) is False
    assert _ordinal_requests_enabled(resolved(limits(enabled=False))) is False
    assert _ordinal_requests_enabled(resolved(None)) is False
    no_correction = SimpleNamespace(settings=SimpleNamespace(correction=None))
    assert _ordinal_requests_enabled(no_correction) is False


def _c2_group(text: str, target: str, *, ordinal_requests: bool) -> tuple[Any, Any, Any]:
    from dataclasses import replace

    from image_correction.observation_audit import placement_proposal_groups

    ledger = c2.make_ledger(text, [("entity", text)], max_excerpt_units=16)
    limits_c2 = replace(
        c2.LIMITS,
        max_placements_per_audit=1,
        ordinal_requests=ordinal_requests,
    )
    grouped = placement_proposal_groups(
        ledger=ledger,
        verdicts=c2.verdicts(c2.MISSING),
        proposals={0: c2.add(target)},
        policy=c2.approved(placement_approval="review_required"),
        limits=limits_c2,
    )
    (group,) = grouped.groups
    return ledger, group, limits_c2


def _reply(
    visible: int, new: int, form: str, span: str, name: str, value: int = 2
) -> dict[str, Any]:
    return {
        "object": name,
        "count_form": form,
        "count_value": value,
        "count_span": span,
        "visible_count": visible,
        "existing_boxes": [[i * 80, 0, i * 80 + 70, 70] for i in range(visible)],
        "scene_objects": [],
        "new_boxes": [[400 + i * 100, 400, 470 + i * 100, 470] for i in range(new)],
        "status": "proposed",
    }


def test_c2_ordinal_reading_places_exactly_one_even_when_more_would_fit() -> None:
    from image_correction.observation_audit import PlacementCode, parse_placement_reply
    from image_correction.observation_audit import validate_placement as validate

    prompt = "a second mug"
    ledger, group, limits_c2 = _c2_group(prompt, "mug", ordinal_requests=True)
    raw = _reply(0, 2, "ordinal", prompt, "mug")
    reply = parse_placement_reply(ledger, group, limits_c2, raw)
    decision = validate(ledger, group, reply, limits_c2, original_prompt=prompt)
    assert decision.code is PlacementCode.COUNT_INCONSISTENT
    prompt = "2 mugs"
    cardinal, counted, limits_counted = _c2_group(prompt, "mugs", ordinal_requests=True)
    raw = _reply(0, 2, "total", prompt, "mugs")
    reply = parse_placement_reply(cardinal, counted, limits_counted, raw)
    decision = validate(cardinal, counted, reply, limits_counted, original_prompt=prompt)
    assert decision.code is None


# F1: a visible count above the reply bound is a named refusal on the automatic path too, and
# is never clamped into a smaller addition.
@pytest.mark.parametrize("listed", [64, 70])
def test_a_visible_count_above_the_reply_bound_is_the_named_bound_refusal(listed: int) -> None:
    fx = placement_fixture("C05")
    _, evidence, _ = planning_inputs(fx.stopped_evidence_bytes)
    reply = dict(evidence.reply_payload)
    reply["visible_count"] = 70
    reply["existing_boxes"] = [[i * 12, 0, i * 12 + 10, 10] for i in range(listed)]
    assert reason_of(lambda: derive_fixture(fx, reply=reply)) == REASON_REPLY_BOUNDS

"""R3-OBJECT-FIT fix round 1 (decisions 473, 474): per-target exclusion and unbounded factors.

CPU only. F1: the "other regions" set is built per target, so one replaced object's margin
never covers another target or another target's host. F2: a huge finite factor (no source
ceiling, decision 315) clips to the frame instead of overflowing a float conversion.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import ImageChops

from image_correction import support_assembly as module
from image_correction.config import ObjectFitSettings
from image_correction.correction_pipeline import SupportStatus
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.masking import encode_binary_mask, validate_mask_png
from image_correction.object_fit import (
    CLIP_FRAME,
    CLIP_HOST_REGION,
    CLIP_OTHER_REGION,
    CLIP_PER_SIDE_CAP,
    OBJECT_FIT_SCOPE_UNSUPPORTED,
)
from tests.unit.test_object_fit import fit, pixels, rects, settings
from tests.unit.test_support_assembly import _mask, _request, with_operation, with_plan


def add_second_replaced_object(payload: dict[str, Any]) -> None:
    payload["edits"][0]["operation"] = "replace"
    payload["entities"].append(
        {
            "id": "e2",
            "description": "Second item.",
            "visibility": "visible",
            "box_xyxy_norm": [0.0, 0.0, 1.0, 1.0],
        }
    )
    payload["regions"].append(
        {
            "id": "r-c",
            "kind": "existing",
            "target_entity_ids": ["e2"],
            "sam_text": "second item",
            "selection": "one",
            "selector_box_xyxy_norm": None,
            "parent_region_id": None,
            "box_xyxy_norm": None,
            "purpose": "A second replaced object.",
        }
    )
    payload["edits"].append(
        dict(payload["edits"][0], id="ed2", target_entity_ids=["e2"], region_ids=["r-c"])
    )


def host_and_second_object(payload: dict[str, Any]) -> None:
    add_second_replaced_object(payload)
    payload["edits"][0]["region_ids"] = ["r-host", "r-sub"]


def two_targets(mutate: Any, kind: str = "visible") -> tuple[Any, Any]:
    request = with_plan(_request(kind), mutate)
    return request, request.reviewed_plan.plan


def apply_fit(
    request: Any,
    plan: Any,
    boxes: dict[str, tuple[int, int, int, int]],
    config: ObjectFitSettings,
):
    request = replace(request, object_fit_settings=config)
    masks = {key: validate_mask_png(_mask(box), width=8, height=8) for key, box in boxes.items()}
    result = module._apply_object_fit(
        request, NATIVE_ONLY_PRESERVATION, module._source_payload(request), masks, (), plan
    )
    assert not isinstance(result, module._SupportFailure), result
    fitted, records = result
    return fitted, {record.region_id: record for record in records}


def test_a_margin_never_covers_another_replaced_object() -> None:
    request, plan = two_targets(add_second_replaced_object)
    boxes = {"r-host": (1, 1, 3, 3), "r-c": (4, 4, 6, 6)}
    fitted, records = apply_fit(request, plan, boxes, settings(3.0))
    assert set(records) == {"r-host", "r-c"}
    for own, other in (("r-host", "r-c"), ("r-c", "r-host")):
        taken = ImageChops.darker(pixels(fitted[own].png), pixels(_mask(boxes[other])))
        assert taken.getbbox() is None
        assert CLIP_OTHER_REGION in records[own].clip_reasons
    # The first target still grows into the free space toward the frame edge.
    assert records["r-host"].applied_box_xyxy[:2] == (0, 0)
    assert fitted["r-host"].area_pixels > 4


def test_a_margin_never_enters_the_host_of_another_target() -> None:
    request, plan = two_targets(host_and_second_object, "host")
    host = _mask((4, 0, 8, 8))
    boxes = {"r-host": (4, 0, 8, 8), "r-sub": (4, 2, 6, 6), "r-c": (2, 2, 4, 4)}
    fitted, records = apply_fit(request, plan, boxes, settings(2.0))
    assert set(records) == {"r-sub", "r-c"}
    assert fitted["r-host"].png == host
    # r-c does not sit on that host, so the host keeps every pixel from r-c's margin ...
    assert ImageChops.darker(pixels(fitted["r-c"].png), pixels(host)).getbbox() is None
    assert records["r-c"].applied_box_xyxy == (1, 1, 4, 5)
    assert records["r-c"].clip_reasons == (CLIP_OTHER_REGION,)
    # ... while r-sub, which does sit on it, grows inside it and no further.
    assert records["r-sub"].clip_reasons == (CLIP_HOST_REGION,)
    assert records["r-sub"].applied_box_xyxy == (4, 0, 7, 8)
    assert ImageChops.subtract(pixels(fitted["r-sub"].png), pixels(host)).getbbox() is None


def test_a_relation_region_in_the_request_refuses_the_option_by_name() -> None:
    request = with_operation(_request(), "replace")
    request = replace(request, object_fit_settings=settings(2.0))
    mask = validate_mask_png(_mask((3, 3, 5, 5)), width=8, height=8)
    failure = module._apply_object_fit(
        request,
        NATIVE_ONLY_PRESERVATION,
        module._source_payload(request),
        {"r-host": mask},
        (_mask((0, 0, 2, 2)),),
        request.reviewed_plan.plan,
    )
    assert isinstance(failure, module._SupportFailure)
    assert (failure.status, failure.reason) == (
        SupportStatus.UNSUPPORTED,
        OBJECT_FIT_SCOPE_UNSUPPORTED,
    )


HOST_REQUEST, HOST_PLAN = two_targets(host_and_second_object, "host")


@given(
    boxes=st.tuples(rects(8, 8), rects(8, 8), rects(8, 8)),
    guard=st.one_of(st.none(), rects(8, 8)),
    allowed=st.one_of(st.none(), rects(8, 8)),
    factor=st.floats(1.01, 6.0, allow_nan=False),
    cap=st.one_of(st.none(), st.integers(1, 6)),
    keep=st.booleans(),
)
def test_property_no_target_margin_reaches_a_pixel_it_does_not_own(
    boxes: tuple[tuple[int, int, int, int], ...],
    guard: tuple[int, int, int, int] | None,
    allowed: tuple[int, int, int, int] | None,
    factor: float,
    cap: int | None,
    keep: bool,
) -> None:
    host_box, sub_box, c_box = boxes
    host = pixels(_mask(host_box))
    sub = ImageChops.darker(host, pixels(_mask(sub_box)))
    if sub.getbbox() is None:
        return
    assert HOST_REQUEST.evidence is not None
    request = replace(
        HOST_REQUEST,
        object_fit_settings=settings(factor, cap=cap, keep_aspect=keep),
        user_mask=None if allowed is None else _mask(allowed),
        evidence=replace(
            HOST_REQUEST.evidence, protected_masks=() if guard is None else (_mask(guard),)
        ),
    )
    originals = {
        "r-host": validate_mask_png(_mask(host_box), width=8, height=8),
        "r-sub": validate_mask_png(encode_binary_mask(sub), width=8, height=8),
        "r-c": validate_mask_png(_mask(c_box), width=8, height=8),
    }
    result = module._apply_object_fit(
        request,
        NATIVE_ONLY_PRESERVATION,
        module._source_payload(request),
        originals,
        (),
        HOST_PLAN,
    )
    assert not isinstance(result, module._SupportFailure)
    fitted, records = result
    assert fitted["r-host"] is originals["r-host"]
    assert {record.region_id for record in records} == {"r-sub", "r-c"}
    for target, parent in (("r-sub", "r-host"), ("r-c", None)):
        before, after = pixels(originals[target].png), pixels(fitted[target].png)
        assert ImageChops.subtract(before, after).getbbox() is None
        added = ImageChops.subtract(after, before)
        # Free to the margin: only this target and its own host; everything else is blocked.
        blocked = [pixels(originals[key].png) for key in originals if key not in {target, parent}]
        if guard is not None:
            blocked.append(pixels(_mask(guard)))
        for mask in blocked:
            assert ImageChops.darker(added, mask).getbbox() is None
        if allowed is not None:
            assert ImageChops.subtract(added, pixels(_mask(allowed))).getbbox() is None
        if parent is not None:
            assert ImageChops.subtract(added, host).getbbox() is None


@pytest.mark.parametrize("keep_aspect", [False, True])
@pytest.mark.parametrize("factor", [1e30, 1e307, 1.7976931348623157e308])
def test_a_huge_finite_factor_clips_to_the_frame_instead_of_overflowing(
    factor: float, keep_aspect: bool
) -> None:
    result = fit((40, 30, 60, 50), settings(factor, keep_aspect=keep_aspect))
    assert result.evidence.clip_reasons == (CLIP_FRAME,)
    expected = (10, 0, 90, 80) if keep_aspect else (0, 0, 100, 80)
    assert result.evidence.applied_box_xyxy == expected
    # The unclipped request is kept as an exact integer, not infinity, and still serializes.
    assert result.evidence.requested_box_xyxy[0] < -(10**29)
    assert result.evidence.model_dump_json()
    capped = fit((40, 30, 60, 50), settings(factor, cap=5, keep_aspect=keep_aspect))
    assert capped.evidence.applied_box_xyxy == (35, 25, 65, 55)
    assert capped.evidence.clip_reasons == (CLIP_PER_SIDE_CAP,)

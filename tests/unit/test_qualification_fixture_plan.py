"""Explicit live-probe choices exercised with CPU-only generated pixels."""

import dataclasses
import io

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction.images_edit_qualification import (
    ImagesEditQualificationError,
    overflow_reference,
    partial_box,
    reference_case_request,
    reference_refusal_probes,
)
from image_correction.qualification_settings import QualificationFixturePlan
from tests.support.qualification import TEST_FIXTURE_PLAN
from tests.unit.test_images_edit_qualification import _flux_capabilities, _probe, _reference_png


def _plan(**changes):
    document = TEST_FIXTURE_PLAN.model_dump(mode="json")
    document.update(changes)
    return QualificationFixturePlan.model_validate(document)


@pytest.mark.parametrize("key", tuple(QualificationFixturePlan.model_fields))
def test_probe_plan_refuses_each_missing_choice(key):
    document = TEST_FIXTURE_PLAN.model_dump(mode="json")
    del document[key]
    with pytest.raises(ValidationError):
        QualificationFixturePlan.model_validate(document)


def test_probe_geometry_and_pixels_follow_the_plan():
    plan = _plan(partial_margin_divisor=5, overflow_reference_side=7, uniform_probe_fill=[3, 8, 21])
    assert partial_box(100, 50, fixture_plan=plan) == (20, 10, 80, 40)
    with Image.open(io.BytesIO(overflow_reference(plan))) as image:
        assert image.size == (7, 7)
        assert image.getpixel((0, 0)) == (3, 8, 21)
    with pytest.raises(ImagesEditQualificationError, match="inside and outside"):
        partial_box(2, 2, fixture_plan=plan)


def test_reference_probe_geometry_and_transfer_text_follow_the_plan():
    plan = _plan(
        geometry_probe_multiples=[[1, 2], [2, 1]],
        non_multiple_probe_shortfall_pixels=3,
        reference_case_id="alternative-probe",
        allowed_transfers=["texture"],
        do_not_transfer=["logos"],
        preservation_text="Retain the background.",
        subject="ceramic object",
        role_description="A surface cue.",
        region_description="The selected surface.",
    )
    probe = _probe(
        "http://127.0.0.1:19000",
        fixture_plan=plan,
        references=(_reference_png((12, 34, 56)),),
        listener_reference_cap=1024,
        listener_size_multiple=8,
        listener_reference_size_policy="one_size",
    )
    cases = dict(reference_refusal_probes(probe))
    assert cases["reference_size_not_multiple"] == ((5, 5),)
    assert cases["reference_geometry_mismatch"] == ((8, 16), (16, 8))
    request = reference_case_request(probe, _flux_capabilities())
    assert request.request_id == "alternative-probe"
    assert request.references[0].allowed_transfers == ("texture",)
    assert request.references[0].do_not_transfer == ("logos",)
    assert request.references[0].subject == "ceramic object"
    assert request.references[0].role_description == "A surface cue."
    assert request.preservation[0].text == "Retain the background."
    assert request.regions[0].description == "The selected surface."
    with pytest.raises(ImagesEditQualificationError, match="shortfall"):
        reference_refusal_probes(dataclasses.replace(probe, listener_size_multiple=2))


@pytest.mark.parametrize(
    "changes",
    [
        {"partial_margin_divisor": 2},
        {"invalid_geometry_divisor": 1},
        {"geometry_probe_multiples": [[1, 1], [1, 1]]},
        {"uniform_probe_fill": [256, 1, 2]},
        {"cap_probe_fill": [-1, 2, 3]},
        {"overflow_reference_side": True},
        {"minimum_fraction_floor": 1.0},
        {"minimum_ab_margin_floor": 1.1},
        {"reference_variants": []},
    ],
)
def test_probe_plan_refuses_indistinguishable_or_invalid_inputs(changes):
    with pytest.raises(ValidationError):
        _plan(**changes)


@given(st.integers(min_value=3, max_value=40), st.integers(min_value=1, max_value=5))
def test_partial_mask_has_inside_and_outside_pixels(divisor, scale):
    plan = _plan(partial_margin_divisor=divisor)
    width, height = divisor * scale, divisor * (scale + 1)
    left, top, right, bottom = partial_box(width, height, fixture_plan=plan)
    assert 0 < left < right < width
    assert 0 < top < bottom < height

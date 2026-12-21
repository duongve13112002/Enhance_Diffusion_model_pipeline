"""R3-GEN-SIZE-REF: the output size of a job that names none follows its first sent reference.

Pure-function, configuration and profile tests (decisions 467, 470, 472). Fail-closed
invariant: a fitted size is on the generator's grid, inside its side bounds, under its pixel
ceiling and either within ``max_aspect_error`` or flagged (``side_limited`` or
``within_tolerance: false`` with the least reachable error). The service-level behaviour is
in ``test_generation_output_size_pipeline``.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import (
    GenerationAspectClampSettings,
    GenerationOutputSizeSettings,
    GenerationPipelineSettings,
)
from image_correction.generation_output_size import (
    OUTPUT_SIZE_UNFITTABLE,
    REASON_EXPLICIT,
    REASON_FIRST_REFERENCE,
    REASON_FIXED,
    REASON_NO_REFERENCE,
    SOURCE_AUTO,
    SOURCE_USER,
    OutputGeometry,
    OutputSizeError,
    ReferenceDims,
    SizeBounds,
    _digest,
    clamp_aspect,
    fit_output_size,
    generator_bounds,
    geometry_matches,
    nearest_aspect_ratio,
    output_size_problem,
    output_size_profile_problem,
    plan_output_size,
    reduce_aspect,
    select_first_reference,
)
from image_correction.generation_registry import batch_measurement_binding
from image_correction.vast_flow_profile import merge_overlay
from tests.support.generation_output_size import BLOCK, CAP, TOLERANCE, block, local
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import (
    C11_THIRD_WINDOW_OVERLAY,
    QWEN4_LMF691_OVERLAY,
    is_partial_overlay,
)
from tests.unit.generation_pipeline_doubles import GENERATOR, pipeline_settings
from tests.unit.test_gemini_generator import gemini_settings

ROOT = Path(__file__).resolve().parents[2]
FLUX_8GB = SizeBounds(16, 64, 1536, CAP)
FLUX_H200 = SizeBounds(16, 64, 2048, CAP)
QWEN = SizeBounds(32, 32, 1536, CAP)
WIDE = SizeBounds(16, 64, 2560, CAP)


def fitted(aspect: tuple[int, int], bounds: SizeBounds = FLUX_8GB, tol: float = TOLERANCE):
    return fit_output_size(aspect, bounds, tol)


# --- the approved examples (decision 470), as exact fit results -------------------------------


def test_example_1_an_auto_reference_of_4096x2430_gives_1328x784_not_1024x1024() -> None:
    fit = fitted(reduce_aspect(4096, 2430))
    assert (fit.width, fit.height) == (1328, 784)
    assert fit.width * fit.height <= CAP and fit.within_tolerance and not fit.side_limited
    assert fit.aspect_error == pytest.approx(0.00491, abs=1e-5)


def test_example_2_the_first_reference_decides_the_aspect_at_the_ceiling() -> None:
    portrait = fitted(reduce_aspect(768, 1024))
    assert (portrait.width, portrait.height) == (880, 1168)  # 896x1184 would exceed the ceiling
    landscape = fitted(reduce_aspect(1920, 1080))
    assert (landscape.width, landscape.height) == (1360, 768)


def test_example_3_a_panorama_keeps_its_aspect_and_is_side_limited_by_the_backend() -> None:
    assert (fitted((5, 1), WIDE).width, fitted((5, 1), WIDE).height) == (2240, 448)
    assert not fitted((5, 1), WIDE).side_limited  # the budget alone gives 2240x448
    small = fitted((5, 1), FLUX_8GB)
    assert (small.width, small.height) == (1520, 304) and small.side_limited
    assert small.unconstrained == (2240, 448) and small.within_tolerance
    large = fitted((5, 1), FLUX_H200)
    assert (large.width, large.height) == (2000, 400) and large.side_limited


def test_example_3_with_the_clamp_on_the_panorama_becomes_two_to_one() -> None:
    aspect, applied = clamp_aspect((5, 1), (1, 2), (2, 1))
    assert (aspect, applied) == ((2, 1), True)
    fit = fitted(aspect)
    assert (fit.width, fit.height) == (1440, 720)
    assert clamp_aspect((1, 5), (1, 2), (2, 1)) == ((1, 2), True)
    assert clamp_aspect((4, 3), (1, 2), (2, 1)) == ((4, 3), False)
    assert clamp_aspect((2, 1), (1, 2), (2, 1)) == ((2, 1), False)  # the bound itself is in


def test_a_square_reference_gives_the_old_default_and_the_qwen_grid_is_32() -> None:
    assert (fitted((1, 1)).width, fitted((1, 1)).height) == (1024, 1024)
    fit = fitted(reduce_aspect(4096, 2430), QWEN)
    assert fit.width % 32 == 0 and fit.height % 32 == 0
    assert (fit.width, fit.height) == (1184, 704)


def test_a_tolerance_the_grid_cannot_reach_is_flagged_not_hidden() -> None:
    fit = fitted((30, 1), FLUX_8GB)
    assert (fit.width, fit.height) == (1536, 64)
    assert not fit.within_tolerance and fit.side_limited and fit.aspect_error == pytest.approx(0.2)


def test_a_looser_tolerance_changes_the_pair() -> None:
    assert (fitted((2, 1), tol=0.02).width, fitted((2, 1), tol=0.02).height) == (1456, 720)
    loose = fitted(reduce_aspect(4096, 2430), tol=0.02)
    assert loose.width * loose.height >= 1328 * 784  # never fewer pixels than the tight rule
    assert loose.aspect_error <= 0.02


def test_no_grid_pair_fits_is_a_closed_refusal() -> None:
    with pytest.raises(OutputSizeError) as caught:
        fit_output_size((1, 1), SizeBounds(16, 64, 1536, 64 * 64 - 1), TOLERANCE)
    assert caught.value.code == OUTPUT_SIZE_UNFITTABLE
    for bounds in (
        SizeBounds(16, 60, 1536, CAP),  # min_side off the grid
        SizeBounds(16, 64, 1530, CAP),  # max_side off the grid
        SizeBounds(16, 128, 64, CAP),  # reversed
        SizeBounds(0, 64, 1536, CAP),
    ):
        with pytest.raises(OutputSizeError):
            fit_output_size((1, 1), bounds, TOLERANCE)
    with pytest.raises(OutputSizeError):
        fit_output_size((1, 1), FLUX_8GB, 0.0)


# --- property -------------------------------------------------------------------------------


def _oracle(aspect: tuple[int, int], bounds: SizeBounds, tol: float):
    """Brute force over every grid pair inside the bounds and the ceiling."""

    pairs = [
        (w, h)
        for w in range(bounds.min_side, bounds.max_side + 1, bounds.grid)
        for h in range(bounds.min_side, bounds.max_side + 1, bounds.grid)
        if w * h <= bounds.pixel_cap
    ]

    def error(pair: tuple[int, int]) -> float:
        return abs(pair[0] * aspect[1] - pair[1] * aspect[0]) / (pair[1] * aspect[0])

    return pairs, error


@settings(max_examples=40, deadline=None)
@given(
    aspect_width=st.integers(1, 3000),
    aspect_height=st.integers(1, 3000),
    grid=st.sampled_from([16, 32]),
    low_steps=st.integers(1, 4),
    high_steps=st.integers(4, 48),
    budget=st.integers(64 * 64, 1_572_864),
    tolerance=st.sampled_from([0.001, 0.005, 0.02, 0.1]),
)
def test_property_every_fit_is_on_the_grid_under_the_ceiling_and_within_tolerance_or_flagged(
    aspect_width: int,
    aspect_height: int,
    grid: int,
    low_steps: int,
    high_steps: int,
    budget: int,
    tolerance: float,
) -> None:
    aspect = reduce_aspect(aspect_width, aspect_height)
    low, high = grid * low_steps, grid * high_steps
    cap = max(budget, low * low)
    bounds = SizeBounds(grid, low, high, cap)
    fit = fit_output_size(aspect, bounds, tolerance)
    assert fit.width % grid == 0 and fit.height % grid == 0
    assert low <= fit.width <= high and low <= fit.height <= high
    assert fit.width * fit.height <= cap
    pairs, error = _oracle(aspect, bounds, tolerance)
    chosen = (fit.width, fit.height)
    assert fit.aspect_error == pytest.approx(error(chosen))
    assert fit.within_tolerance == (error(chosen) <= tolerance)
    in_tolerance = [pair for pair in pairs if error(pair) <= tolerance]
    if in_tolerance:
        # Within tolerance whenever any pair can be, and no in-tolerance pair is bigger.
        assert fit.within_tolerance
        assert fit.width * fit.height == max(w * h for w, h in in_tolerance)
    else:
        # Otherwise the least reachable error, and the result says it is out of tolerance.
        assert not fit.within_tolerance
        assert error(chosen) == pytest.approx(min(error(pair) for pair in pairs))
    inside = all(low <= side <= high for side in fit.unconstrained)
    assert fit.side_limited == (not inside)
    if not fit.side_limited:
        assert fit.unconstrained == chosen
    # A flagged result is never silent: tolerance missed without a side bound is the grid's.
    assert fit.within_tolerance or fit.side_limited or not in_tolerance


@settings(max_examples=25, deadline=None)
@given(w=st.integers(1, 3000), h=st.integers(1, 3000), clamp_low=st.integers(1, 4))
def test_property_the_clamped_aspect_stays_inside_the_range(w: int, h: int, clamp_low: int) -> None:
    low, high = (1, clamp_low), (clamp_low, 1)
    aspect, applied = clamp_aspect(reduce_aspect(w, h), low, high)
    assert low[0] * aspect[1] <= aspect[0] * low[1] and aspect[0] * high[1] <= high[0] * aspect[1]
    assert applied == (aspect != reduce_aspect(w, h))


# --- the selection rule (pure; production admission still refuses user references) ------------


def dims(kind: str, ordinal: int, width: int, height: int) -> ReferenceDims:
    return ReferenceDims(
        kind, ordinal, f"asset-{ordinal}", f"{ordinal:064x}", width, height, ordinal
    )


def test_example_2_user_references_win_in_the_users_order_else_the_first_sent_auto_one() -> None:
    first, second = dims(SOURCE_USER, 1, 768, 1024), dims(SOURCE_USER, 2, 1920, 1080)
    auto = (dims(SOURCE_AUTO, 1, 4096, 2430),)
    assert select_first_reference((first, second), auto) is first
    assert select_first_reference((second, first), auto) is second  # the user's order, not size
    assert select_first_reference((), auto) is auto[0]
    assert select_first_reference((), ()) is None
    later = (dims(SOURCE_AUTO, 1, 768, 1024), dims(SOURCE_AUTO, 2, 1920, 1080))
    assert select_first_reference((), later) is later[0]  # first of the sent plan, not the last


def test_nearest_aspect_ratio_takes_the_first_of_two_equally_near_ratios() -> None:
    assert nearest_aspect_ratio((1, 1), ("2:1", "1:2")) == "2:1"
    assert nearest_aspect_ratio((1, 1), ("1:2", "2:1")) == "1:2"


# --- the plan and its record ------------------------------------------------------------------


def plan(first: ReferenceDims | None, *, explicit: bool = False, **updates: Any):
    return plan_output_size(
        settings=block(**updates), generator=local(), explicit=explicit, first=first
    )


def test_example_1_the_plan_records_source_aspect_fit_and_a_binding_digest() -> None:
    result = plan(dims(SOURCE_AUTO, 1, 4096, 2430))
    document = result.document
    assert result.geometry == OutputGeometry(aspect_ratio=None, size="1328x784")
    assert document["reason"] == REASON_FIRST_REFERENCE and document["applied"] is True
    assert document["source"]["kind"] == SOURCE_AUTO and document["source"]["width"] == 4096
    assert document["source"]["reference_asset_id"] == "asset-1"
    assert document["source"]["verified_roster_index"] == 1
    assert document["reference_aspect"] == "2048:1215"
    assert document["fit"]["side_limited"] is False and document["fit"]["pixel_cap"] == CAP
    assert document["clamp"] is None and document["approximated"] is None
    assert output_size_problem(document) is None and geometry_matches(document, result.geometry)


def test_the_plan_digest_follows_every_setting_and_the_source() -> None:
    base = plan(dims(SOURCE_AUTO, 1, 4096, 2430)).document["sha256"]
    assert plan(dims(SOURCE_AUTO, 1, 4096, 2430)).document["sha256"] == base
    assert plan(dims(SOURCE_AUTO, 1, 4096, 2431)).document["sha256"] != base
    assert plan(dims(SOURCE_AUTO, 1, 4096, 2430), max_aspect_error=0.02).document["sha256"] != base
    assert plan(dims(SOURCE_AUTO, 1, 4096, 2430), pixel_budget=262_144).document["sha256"] != base


def test_the_clamp_records_the_original_and_the_clamped_aspect() -> None:
    clamp = {"enabled": True, "min": "1:2", "max": "2:1"}
    result = plan(dims(SOURCE_AUTO, 1, 5000, 1000), aspect_clamp=clamp)
    assert result.geometry == OutputGeometry(None, "1440x720")
    assert result.document["clamp"] == {
        "applied": True,
        "original_aspect": "5:1",
        "clamped_aspect": "2:1",
    }
    inside = plan(dims(SOURCE_AUTO, 1, 4000, 3000), aspect_clamp=clamp)
    assert inside.document["clamp"]["applied"] is False
    off = plan(dims(SOURCE_AUTO, 1, 5000, 1000))
    assert off.document["clamp"] is None and off.document["fit"]["side_limited"] is True


def test_nothing_changes_for_an_explicit_request_a_fixed_policy_or_no_reference() -> None:
    first = dims(SOURCE_AUTO, 1, 4096, 2430)
    cases = (
        (plan(first, explicit=True), REASON_EXPLICIT),
        (plan(first, policy="fixed"), REASON_FIXED),
        (plan(None), REASON_NO_REFERENCE),
    )
    for result, reason in cases:
        assert result.geometry is None and result.document["reason"] == reason
        assert result.document["applied"] is False and result.document["size"] is None
        assert output_size_problem(result.document) is None
        assert geometry_matches(result.document, None)


def test_the_binding_and_problem_checks_refuse_a_tampered_record() -> None:
    result = plan(dims(SOURCE_AUTO, 1, 4096, 2430))
    document = copy.deepcopy(result.document)
    document["size"] = "1024x1024"
    assert output_size_problem(document) == "digest"
    assert not geometry_matches(document, result.geometry)
    assert not geometry_matches(result.document, OutputGeometry(None, "1024x1024"))
    assert not geometry_matches(result.document, None)
    assert output_size_problem({**result.document, "extra": 1}) == "keys"
    assert output_size_problem(None) == "keys"
    assert output_size_problem({**result.document, "reason": "other"}) == "schema_or_reason"
    assert not geometry_matches(plan(None).document, OutputGeometry(None, "1024x1024"))


def test_an_aspect_both_side_bounds_make_unattainable_keeps_the_closest_pair_and_says_so() -> None:
    """100:1 on 64..1536 cannot be reached: not refused, the closest pair with its flags."""

    result = plan(dims(SOURCE_AUTO, 1, 10_000, 100))
    assert result.geometry == OutputGeometry(None, "1536x64")
    fit = result.document["fit"]
    assert fit["side_limited"] is True and fit["within_tolerance"] is False
    assert fit["closest_pair"] is True and fit["aspect_error"] == pytest.approx(0.76)
    assert fit["unconstrained_size"] != "1536x64"
    assert output_size_problem(result.document) is None
    assert output_size_profile_problem(result.document, block()) is None
    # The pairs that do reach the aspect are not flagged as closest-only.
    reached = plan(dims(SOURCE_AUTO, 1, 4096, 2430)).document["fit"]
    assert reached["closest_pair"] is False and reached["within_tolerance"] is True
    # Refusal stays for "no grid pair fits at all".
    with pytest.raises(OutputSizeError) as caught:
        fit_output_size((100, 1), SizeBounds(16, 64, 1536, 64 * 64 - 1), TOLERANCE)
    assert caught.value.code == OUTPUT_SIZE_UNFITTABLE


def resealed(document: dict[str, Any], **changes: Any) -> dict[str, Any]:
    copied = {**copy.deepcopy(document), **changes}
    copied["sha256"] = _digest({key: value for key, value in copied.items() if key != "sha256"})
    return copied


def test_a_record_must_carry_the_loaded_profiles_block_and_reproduce_its_fit() -> None:
    result = plan(dims(SOURCE_AUTO, 1, 4096, 2430))
    document = result.document
    assert output_size_profile_problem(document, block()) is None
    for key, update in (
        ("policy", {"policy": "fixed"}),
        ("pixel_budget", {"pixel_budget": 262_144}),
        ("max_aspect_error", {"max_aspect_error": 0.02}),
        ("aspect_clamp", {"aspect_clamp": {"enabled": True, "min": "1:2", "max": "2:1"}}),
        ("aspect_clamp", {"aspect_clamp": {"enabled": False, "min": "1:3", "max": "2:1"}}),
    ):
        assert output_size_profile_problem(document, block(**update)) == f"profile_mismatch_{key}"
    fit = document["fit"]
    shifted = {**fit, "width": 1344, "height": 768}
    assert output_size_profile_problem(
        resealed(document, fit=shifted, size="1344x768"), block()
    ) == ("fit_differs")
    assert (
        output_size_profile_problem(resealed(document, size="1344x768"), block()) == "fit_differs"
    )
    assert output_size_profile_problem(
        resealed(document, fit={**fit, "pixel_cap": 2**22}), block()
    ) == ("fit_above_budget")
    assert output_size_profile_problem(resealed(document, fit={**fit, "grid": 0}), block()) == (
        "fit_unfittable"
    )
    assert output_size_profile_problem(resealed(document, fit=None), block()) == "fit_missing"
    assert (
        output_size_profile_problem(resealed(document, reference_aspect="4:3"), block())
        == "reference_aspect_differs"
    )
    source = {**document["source"], "height": 2431}
    assert output_size_profile_problem(resealed(document, source=source), block()) == (
        "reference_aspect_differs"
    )
    assert output_size_profile_problem(resealed(document, source=None), block()) == (
        "record_malformed"
    )


def test_a_record_must_reproduce_its_clamp_and_its_hosted_choice() -> None:
    enabled = block(aspect_clamp={"enabled": True, "min": "1:2", "max": "2:1"})
    clamped = plan(dims(SOURCE_AUTO, 1, 5000, 1000), aspect_clamp=enabled.aspect_clamp.model_dump())
    assert output_size_profile_problem(clamped.document, enabled) is None
    untouched = {"applied": False, "original_aspect": "5:1", "clamped_aspect": "5:1"}
    wrong = resealed(clamped.document, clamp=untouched)
    assert output_size_profile_problem(wrong, enabled) == "clamp_differs"
    assert output_size_profile_problem(resealed(clamped.document, clamp=None), enabled) == (
        "clamp_differs"
    )
    hosted = plan_output_size(
        settings=block(),
        generator=gemini_settings(),
        explicit=False,
        first=dims(SOURCE_AUTO, 1, 4096, 2430),
    ).document
    assert output_size_profile_problem(hosted, block()) is None
    assert output_size_profile_problem(resealed(hosted, aspect_ratio="1:1"), block()) == (
        "hosted_differs"
    )
    unapplied = plan(dims(SOURCE_AUTO, 1, 4096, 2430), policy="fixed").document
    assert output_size_profile_problem(unapplied, block(policy="fixed")) is None
    assert output_size_profile_problem(unapplied, block()) == "profile_mismatch_policy"


def test_a_measured_batch_or_a_smaller_generator_limit_lowers_the_ceiling() -> None:
    generator = local()
    assert generator_bounds(generator, CAP).pixel_cap == CAP
    assert generator_bounds(generator, 10**9).pixel_cap == generator.client.request.max_pixels
    batch = generator.batch.model_copy(update={"status": "measured"})
    measured = generator.model_copy(update={"batch": batch})
    assert generator_bounds(measured, 10**9).pixel_cap == 1024 * 1024
    assert generator_bounds(generator, CAP).grid == 16


# --- a hosted generator takes the nearest allowed aspect ratio ----------------------------------


def test_nearest_aspect_ratio_is_by_log_ratio_and_first_on_a_tie() -> None:
    allowed = ("1:1", "3:2", "16:9", "9:16", "21:9")
    assert nearest_aspect_ratio((2048, 1215), allowed) == "16:9"
    assert nearest_aspect_ratio((5, 1), allowed) == "21:9"
    assert nearest_aspect_ratio((1, 5), allowed) == "9:16"
    assert nearest_aspect_ratio((1, 1), allowed) == "1:1"
    assert nearest_aspect_ratio((4, 3), ("3:2", "5:4", "1:1")) in {"3:2", "5:4"}
    with pytest.raises(OutputSizeError):
        nearest_aspect_ratio((1, 1), ())


def test_a_hosted_generator_records_the_requested_and_the_chosen_ratio() -> None:
    generator = gemini_settings()
    result = plan_output_size(
        settings=block(),
        generator=generator,
        explicit=False,
        first=dims(SOURCE_AUTO, 1, 4096, 2430),
    )
    assert result.geometry is not None and result.geometry.size is None
    assert result.geometry.aspect_ratio in generator.allowed_aspect_ratios
    document = result.document
    assert document["fit"] is None and document["size"] is None
    assert document["approximated"] == {
        "requested": "2048:1215",
        "chosen": result.geometry.aspect_ratio,
    }
    exact = plan_output_size(
        settings=block(),
        generator=generator,
        explicit=False,
        first=dims(SOURCE_AUTO, 1, 1920, 1080),
    )
    assert exact.document["approximated"] is None and exact.geometry.aspect_ratio == "16:9"
    assert output_size_problem(document) is None


# --- configuration: override and refusal per key (decision 315) --------------------------------


def test_the_committed_values_are_the_off_clamp_one_megapixel_first_reference_rule() -> None:
    parsed = block()
    assert parsed.policy == "first_reference" and parsed.pixel_budget == CAP
    assert parsed.aspect_clamp.enabled is False and parsed.max_aspect_error == TOLERANCE


def test_a_non_default_block_is_accepted_and_reaches_the_pipeline() -> None:
    custom = {
        "policy": "fixed",
        "pixel_budget": 262_144,
        "max_aspect_error": 0.02,
        "aspect_clamp": {"enabled": True, "min": "3:4", "max": "4:3"},
    }
    parsed = GenerationOutputSizeSettings.model_validate(custom)
    assert parsed.model_dump() == custom
    assert pipeline_settings(output_size=parsed).output_size.pixel_budget == 262_144
    assert parsed.aspect_clamp.bounds() == ((3, 4), (4, 3))


def test_the_pipeline_requires_the_output_size_block() -> None:
    values = pipeline_settings().model_dump(mode="python")
    del values["output_size"]
    with pytest.raises(ValidationError, match="declare every section explicitly"):
        GenerationPipelineSettings.model_validate(values)


@pytest.mark.parametrize("name", sorted(BLOCK))
def test_every_output_size_key_must_be_declared(name: str) -> None:
    values = copy.deepcopy(BLOCK)
    del values[name]
    with pytest.raises(ValidationError, match="declare every setting"):
        GenerationOutputSizeSettings.model_validate(values)


@pytest.mark.parametrize("name", ["enabled", "min", "max"])
def test_every_clamp_key_must_be_declared(name: str) -> None:
    values = copy.deepcopy(BLOCK["aspect_clamp"])
    del values[name]
    with pytest.raises(ValidationError, match="declare every setting"):
        GenerationAspectClampSettings.model_validate(values)


@pytest.mark.parametrize(
    "updates",
    [
        {"policy": "last_reference"},
        {"policy": None},
        {"policy": 1},
        {"pixel_budget": 0},
        {"pixel_budget": -1},
        {"pixel_budget": 1_048_576.0},
        {"pixel_budget": "1048576"},
        {"pixel_budget": True},
        {"max_aspect_error": 0.0},
        {"max_aspect_error": 1.0},
        {"max_aspect_error": -0.1},
        {"max_aspect_error": float("nan")},
        {"max_aspect_error": 1},
        {"max_aspect_error": True},
        {"extra": 1},
    ],
)
def test_output_size_refuses_invalid_values(updates: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        GenerationOutputSizeSettings.model_validate({**copy.deepcopy(BLOCK), **updates})


@pytest.mark.parametrize(
    "clamp",
    [
        {"enabled": 1, "min": "1:2", "max": "2:1"},
        {"enabled": "false", "min": "1:2", "max": "2:1"},
        {"enabled": True, "min": "2:1", "max": "1:2"},  # min above max
        {"enabled": True, "min": "2:4", "max": "2:1"},  # not in lowest terms
        {"enabled": True, "min": "0:1", "max": "2:1"},
        {"enabled": True, "min": "1/2", "max": "2:1"},
        {"enabled": True, "min": "1:2", "max": "20001:1"},
        {"enabled": True, "min": 0.5, "max": "2:1"},
        {"enabled": False, "min": "2:1", "max": "1:2"},  # validated even when off
        {"enabled": True, "min": "1:2", "max": "2:1", "extra": 1},
    ],
)
def test_the_aspect_clamp_refuses_invalid_values(clamp: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        GenerationAspectClampSettings.model_validate(clamp)


def test_the_pixel_budget_is_checked_against_every_enabled_generator() -> None:
    values = pipeline_settings().model_dump(mode="python")
    request = values["generators"][GENERATOR]["client"]["request"]
    above = {**values["output_size"], "pixel_budget": request["max_pixels"] + 1}
    with pytest.raises(ValidationError, match="exceeds generator"):
        GenerationPipelineSettings.model_validate({**values, "output_size": above})
    below = {**values["output_size"], "pixel_budget": request["min_side"] ** 2 - 1}
    with pytest.raises(ValidationError, match="min_side squared"):
        GenerationPipelineSettings.model_validate({**values, "output_size": below})
    at_limit = {**values["output_size"], "pixel_budget": request["max_pixels"]}
    GenerationPipelineSettings.model_validate({**values, "output_size": at_limit})


def test_a_measured_batch_bounds_the_budget_by_its_measured_size() -> None:
    values = pipeline_settings().model_dump(mode="python")
    client = pipeline_settings().generators[GENERATOR].client
    values["generators"][GENERATOR]["batch"].update(
        status="measured",
        measurement_sha256="a" * 64,
        measured_binding_sha256=batch_measurement_binding(client),
        seconds_per_call=10.0,
    )
    measured = 1024 * 1024  # the committed request.size
    GenerationPipelineSettings.model_validate(
        {**values, "output_size": {**values["output_size"], "pixel_budget": measured}}
    )
    with pytest.raises(ValidationError, match=r"measured request\.size"):
        GenerationPipelineSettings.model_validate(
            {**values, "output_size": {**values["output_size"], "pixel_budget": measured + 1}}
        )


# --- profiles -------------------------------------------------------------------------------------


def _profiles_with_a_pipeline() -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for path in sorted(tracked_configs(ROOT, "*.y*ml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and "generation_pipeline" in raw:
            found[path.relative_to(ROOT).as_posix()] = raw
    return found


# Partial overlays merged onto a base profile: they carry no ``reference_send`` either. The three
# route-a overlays after route-a-generation change only concept_selection values or a provider.
# The Vast arm and flow overlays are partial the same way and are found by path; the five named
# above stay listed, so a new overlay of another kind is swept as a profile until it is named.
OVERLAYS = {
    "configs/overlays/gemini-generator.example.yaml",
    "configs/overlays/route-a-generation.example.yaml",
    "configs/overlays/route-a-generation-context.example.yaml",
    "configs/overlays/route-a-local-vlm.example.yaml",
    "configs/overlays/route-a-measurement.example.yaml",
    # T-E2f: the model-memory overlay carries only the ``model_memory_pass`` block.
    "configs/overlays/model-memory-pass.example.yaml",
} | {name for name in _profiles_with_a_pipeline() if is_partial_overlay(name)}
PROFILES = tuple(name for name in _profiles_with_a_pipeline() if name not in OVERLAYS)
LAPTOP_3_OVERLAY = f"configs/overlays/{C11_THIRD_WINDOW_OVERLAY}"


@pytest.mark.parametrize("profile", (*PROFILES, LAPTOP_3_OVERLAY))
def test_every_committed_profile_states_the_same_off_clamp_output_size(profile: str) -> None:
    raw = _profiles_with_a_pipeline()[profile]
    if profile == LAPTOP_3_OVERLAY:
        assert "output_size" not in raw["generation_pipeline"]
        base = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
        merge_overlay(base, raw)
        raw = base
    section = raw["generation_pipeline"]["output_size"]
    assert GenerationOutputSizeSettings.model_validate(section).model_dump() == BLOCK


@pytest.mark.parametrize("profile", sorted(OVERLAYS))
def test_the_overlays_name_no_output_size_so_the_run_439_pins_do_not_change(profile: str) -> None:
    section = _profiles_with_a_pipeline()[profile]["generation_pipeline"]
    if profile == f"configs/overlays/{QWEN4_LMF691_OVERLAY}":
        assert section is None
        return
    assert "output_size" not in section and "reference_send" not in section

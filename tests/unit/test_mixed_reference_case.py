"""R3-Q2-EDITOR (decision 449): invariants of the mixed-size reference case."""

from __future__ import annotations

import math
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.images_edit_served_evidence import (
    FLUX_PIPELINE_SIZE_FLOOR,
    MIXED_REFERENCE_CASE,
    expected_reference_tensor_sizes,
    mixed_reference_sizes,
    require_mixed_reference_case,
)


def _case(sizes: list[list[int]], multiple: int, cap: int, **changes: Any) -> dict[str, Any]:
    return {
        "case": MIXED_REFERENCE_CASE,
        "status": 200,
        "reference_count": 2,
        "reference_sizes": sizes,
        "expected_reference_tensor_sizes": expected_reference_tensor_sizes(
            [(width, height) for width, height in sizes]
        ),
        "size_multiple": multiple,
        "pipeline_size_floor": FLUX_PIPELINE_SIZE_FLOOR,
        "listener_reference_cap": cap,
        "candidate_check_passed": True,
        **changes,
    }


@given(st.integers(min_value=1, max_value=128))
def test_mixed_sizes_are_a_landscape_and_a_portrait_the_pipeline_keeps_whole(
    multiple: int,
) -> None:
    landscape, portrait = mixed_reference_sizes(multiple)
    assert landscape[0] > landscape[1] and portrait[0] < portrait[1]
    assert landscape == portrait[::-1]
    assert all(side % multiple == 0 and side % FLUX_PIPELINE_SIZE_FLOOR == 0 for side in landscape)
    # No pad, no crop: each tensor is its own sent size.
    assert expected_reference_tensor_sizes([landscape, portrait]) == [
        list(landscape),
        list(portrait),
    ]
    assert math.lcm(multiple, FLUX_PIPELINE_SIZE_FLOOR) <= min(landscape + portrait)


@given(st.integers(min_value=1, max_value=4_096), st.integers(min_value=1, max_value=4_096))
def test_the_tensor_size_is_the_own_size_floored_and_never_larger(width: int, height: int) -> None:
    ((tensor_width, tensor_height),) = expected_reference_tensor_sizes([(width, height)])
    assert tensor_width <= width and tensor_height <= height
    assert tensor_width % FLUX_PIPELINE_SIZE_FLOOR == 0 == tensor_height % FLUX_PIPELINE_SIZE_FLOOR
    assert (tensor_width, tensor_height) == (width, height) or (
        width % FLUX_PIPELINE_SIZE_FLOOR or height % FLUX_PIPELINE_SIZE_FLOOR
    )


# Mostly multiples of 16 (so valid pairs occur), with arbitrary sides to probe the refusals.
_SIDES = st.one_of(st.integers(1, 256), st.integers(1, 16).map(lambda units: units * 16))


@given(
    st.lists(st.tuples(_SIDES, _SIDES), min_size=2, max_size=2),
    st.sampled_from([1, 2, 4, 8, 16, 32, 48, 64]),
    st.one_of(st.integers(1, 70_000), st.sampled_from([512, 1_024, 4_096, 65_536])),
)
def test_the_case_is_accepted_exactly_when_its_invariants_hold(
    pairs: list[tuple[int, int]], multiple: int, cap: int
) -> None:
    sizes = [list(pair) for pair in pairs]
    floor = FLUX_PIPELINE_SIZE_FLOOR
    expected = (
        sorted(width > height for width, height in pairs) == [False, True]
        and all(width != height for width, height in pairs)
        and all(side % multiple == 0 and side % floor == 0 for pair in pairs for side in pair)
        and all(width * height <= cap for width, height in pairs)
    )
    case = _case(sizes, multiple, cap)
    if expected:
        assert require_mixed_reference_case([case], size_multiple=multiple, cap=cap) is case
    else:
        with pytest.raises(ValueError):
            require_mixed_reference_case([case], size_multiple=multiple, cap=cap)


def test_a_side_the_pipeline_would_floor_is_named_even_when_the_listener_accepts_it() -> None:
    # A listener multiple of 8 admits 24, which the 16-pixel pipeline floor would crop to 16.
    case = _case([[24, 8], [8, 24]], 8, 1_024)
    with pytest.raises(ValueError, match="would floor"):
        require_mixed_reference_case([case], size_multiple=8, cap=1_024)


@pytest.mark.parametrize("cases", [None, "x", (), {}, [None], [{"case": "reference"}]])
def test_a_missing_or_malformed_case_list_is_refused(cases: Any) -> None:
    with pytest.raises(ValueError, match="exactly one"):
        require_mixed_reference_case(cases, size_multiple=8, cap=1_024)


@pytest.mark.parametrize(("multiple", "cap"), [(None, 1_024), (8, None), (0, 1_024)])
def test_a_listener_without_geometry_refuses_the_case(multiple: Any, cap: Any) -> None:
    landscape, portrait = mixed_reference_sizes(8)
    case = _case([list(landscape), list(portrait)], 8, 1_024)
    with pytest.raises(ValueError, match="no listener geometry"):
        require_mixed_reference_case([case], size_multiple=multiple, cap=cap)

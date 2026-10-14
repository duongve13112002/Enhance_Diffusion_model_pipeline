"""Run-length masks and singular/plural probes of the SAM count dump (R-256; decision 330).

CPU only, no model. The invariants: a mask round-trips through its runs exactly, the overlap
metrics equal a brute-force pixel count, and a malformed run list is refused rather than read.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.sam_mask_rle import (
    RunLengthMask,
    containment,
    decode_runs,
    encode_array,
    encode_runs,
    intersection_area,
    iou,
    overlap,
)
from image_correction.sam_phrase_variants import plural_of, singular_of


@st.composite
def pixel_grids(draw: Any, shared: tuple[int, int] | None = None) -> np.ndarray:
    height, width = shared or (draw(st.integers(1, 6)), draw(st.integers(1, 6)))
    cells = draw(st.lists(st.booleans(), min_size=height * width, max_size=height * width))
    return np.array(cells, dtype=bool).reshape(height, width)


@given(pixel_grids())
def test_a_mask_round_trips_through_its_runs(grid: np.ndarray) -> None:
    mask = encode_array(grid)
    flat = [int(item) for item in grid.reshape(-1)]
    assert decode_runs(mask) == flat
    assert mask == encode_runs(flat, *grid.shape)
    assert mask.area == int(grid.sum())
    assert RunLengthMask.from_record(mask.to_record()) == mask
    assert sum(mask.counts) == grid.size


def test_a_mask_starting_set_has_an_empty_first_run() -> None:
    mask = encode_array(np.array([[1, 1, 0], [0, 1, 1]], dtype=bool))
    assert mask.counts == (0, 2, 2, 2)
    assert mask.intervals() == [(0, 2), (4, 6)]


@given(st.data())
def test_overlap_metrics_equal_a_brute_force_pixel_count(data: st.DataObject) -> None:
    shape = (data.draw(st.integers(1, 5)), data.draw(st.integers(1, 5)))
    first = data.draw(pixel_grids(shared=shape))
    second = data.draw(pixel_grids(shared=shape))
    inter = int((first & second).sum())
    union = int((first | second).sum())
    a, b = encode_array(first), encode_array(second)
    assert intersection_area(a, b) == inter
    assert iou(a, b) == (inter / union if union else 0.0)
    smaller = min(int(first.sum()), int(second.sum()))
    assert containment(a, b) == (inter / smaller if smaller else 0.0)
    assert overlap("iou", a, b) == iou(a, b) and overlap("containment", a, b) == containment(a, b)


def test_masks_of_different_sizes_and_unknown_metrics_are_refused() -> None:
    a = encode_array(np.ones((2, 2), dtype=bool))
    b = encode_array(np.ones((2, 3), dtype=bool))
    with pytest.raises(ValueError, match="different sizes"):
        intersection_area(a, b)
    with pytest.raises(ValueError, match="unknown overlap metric"):
        overlap("dice", a, a)


@pytest.mark.parametrize(
    "counts",
    [
        (),  # no runs
        (3, 0, 1),  # an empty later run
        (-1, 5),  # a negative first run
        (1, 2),  # sums to 3, not 4
        (1, 4, 1),  # sums to 6, not 4
        (True, 3),  # bool is not a run length
        (1.0, 3),
    ],
)
def test_a_malformed_run_list_is_refused(counts: tuple[Any, ...]) -> None:
    with pytest.raises(ValueError, match="run length"):
        RunLengthMask(height=2, width=2, counts=counts)


@pytest.mark.parametrize("size", [(0, 2), (2, 0), (-1, 2), (True, 2)])
def test_a_non_positive_or_non_integer_size_is_refused(size: tuple[Any, Any]) -> None:
    with pytest.raises(ValueError, match="positive integer size"):
        RunLengthMask(height=size[0], width=size[1], counts=(1,))


@pytest.mark.parametrize(
    "record",
    [
        None,
        [],
        {"size": [2, 2]},
        {"size": [2, 2], "counts": [4], "extra": 1},
        {"size": 4, "counts": [4]},
    ],
)
def test_a_malformed_run_record_is_refused(record: object) -> None:
    with pytest.raises(ValueError, match="run-length record"):
        RunLengthMask.from_record(record)


# --- singular and plural probes ------------------------------------------------------------------

IRREGULAR = {"person": "people", "child": "children", "bus": "buses", "cookie": "cookies"}


@pytest.mark.parametrize(
    ("phrase", "singular", "plural"),
    [
        ("eggs", "egg", "eggs"),
        ("egg", "egg", "eggs"),
        ("red apples", "red apple", "red apples"),
        ("boxes", "box", "boxes"),
        ("box", "box", "boxes"),
        ("candies", "candy", "candies"),
        ("candy", "candy", "candies"),
        ("toy", "toy", "toys"),
        ("glass", "glass", "glasses"),
        ("houses", "house", "houses"),
        ("house", "house", "houses"),
        ("cheeses", "cheese", "cheeses"),
        ("sizes", "size", "sizes"),
        ("buzzes", "buzz", "buzzes"),
        ("benches", "bench", "benches"),
        ("people", "person", "people"),
        ("person", "person", "people"),
        ("small children", "small child", "small children"),
        ("bus", "bus", "buses"),
        ("cookies", "cookie", "cookies"),
        ("coffee-mugs", "coffee-mug", "coffee-mugs"),
    ],
)
def test_variants_inflect_the_last_token_with_the_profile_irregulars(
    phrase: str, singular: str, plural: str
) -> None:
    assert singular_of(phrase, IRREGULAR) == singular
    assert plural_of(phrase, IRREGULAR) == plural


def test_without_the_irregular_table_a_regular_rule_is_applied() -> None:
    # Why the table exists: the regular rules alone cannot know that "bus" is singular.
    assert singular_of("bus", {}) == "bu"
    assert singular_of("bus", {"bus": "buses"}) == "bus"


@given(st.from_regex(r"([a-z]{1,8} ){0,2}[a-z]{3,8}", fullmatch=True))
def test_a_variant_keeps_the_leading_tokens_and_a_plural_stays_plural(phrase: str) -> None:
    # The last token has at least three letters: "as" -> "ases" is the regular rules' limit.
    for inflect in (singular_of, plural_of):
        result = inflect(phrase, IRREGULAR)
        assert result.split(" ")[:-1] == phrase.split(" ")[:-1]
        assert result  # never empty
    plural = plural_of(phrase, IRREGULAR)
    assert plural_of(plural, IRREGULAR) == plural

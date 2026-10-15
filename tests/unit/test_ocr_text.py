"""Pure ``ocr-v1`` text and geometry rules; no model, process or image is involved."""

from __future__ import annotations

import math

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import ocr_text
from image_correction.ocr_text import (
    box_of,
    parse_spotting,
    plain_text,
    rescale_points,
    simple_polygon,
    split_ocr_lines,
    spotting_points,
)

QUAD = "".join(f"<|LOC_{n}|>" for n in (10, 20, 110, 20, 110, 60, 10, 60))


def row(text: str, tokens: str = QUAD) -> str:
    return f"{text}{tokens}"


def test_spotting_parses_rows_and_end_marker() -> None:
    parsed = parse_spotting(f"{row('SALE')}\n{row('50% off')}</s>", stopped_at_limit=False)
    assert [r.text for r in parsed.rows] == ["SALE", "50% off"]
    assert parsed.rows[0].points == (10, 20, 110, 20, 110, 60, 10, 60)
    assert parsed.malformed_rows == 0
    assert parsed.truncated is False


def test_spotting_end_marker_only_is_empty_and_not_malformed() -> None:
    parsed = parse_spotting("</s>", stopped_at_limit=False)
    assert parsed.rows == ()
    assert parsed.malformed_rows == 0


def test_spotting_range_is_inclusive_of_1000_and_refuses_above() -> None:
    top = "".join(f"<|LOC_{n}|>" for n in (0, 0, 1000, 0, 1000, 1000, 0, 1000))
    assert len(parse_spotting(row("A", top), stopped_at_limit=False).rows) == 1
    over = "".join(f"<|LOC_{n}|>" for n in (0, 0, 1001, 0, 1000, 1000, 0, 1000))
    parsed = parse_spotting(row("A", over), stopped_at_limit=False)
    assert parsed.rows == ()
    assert parsed.malformed_rows == 1


@pytest.mark.parametrize(
    "line",
    [
        "no tokens at all",
        row("A", "<|LOC_1|><|LOC_2|>"),
        row("A", QUAD + "<|LOC_9|>"),
        row("", QUAD),
        row("   ", QUAD),
        "A<|LOC_1|>B" + QUAD,
        QUAD + "trailing text",
        row("A", QUAD)[:-4],
        row("A", "<|LOC_-1|>" * 8),
        row("A", "<|LOC_x|>" * 8),
        "A<|im_end|>" + QUAD,
    ],
)
def test_spotting_malformed_rows_are_counted_never_guessed(line: str) -> None:
    parsed = parse_spotting(f"{row('OK')}\n{line}", stopped_at_limit=False)
    assert [r.text for r in parsed.rows] == ["OK"]
    assert parsed.malformed_rows == 1


def test_spotting_limit_stop_is_flagged_and_complete_final_row_survives() -> None:
    parsed = parse_spotting(f"{row('A')}\n{row('B')}\n{row('C')[:-6]}", stopped_at_limit=True)
    assert parsed.truncated is True
    assert [r.text for r in parsed.rows] == ["A", "B"]
    assert parsed.malformed_rows == 1
    whole = parse_spotting(f"{row('A')}\n{row('B')}", stopped_at_limit=True)
    assert [r.text for r in whole.rows] == ["A", "B"]


def test_spotting_text_is_kept_verbatim() -> None:
    odd = "x < y &amp; <b>z</b>​‮  é"
    parsed = parse_spotting(row(odd), stopped_at_limit=False)
    assert parsed.rows[0].text == odd


def test_spotting_blank_lines_are_ignored() -> None:
    parsed = parse_spotting(f"\n{row('A')}\n\n \n{row('B')}\n", stopped_at_limit=False)
    assert len(parsed.rows) == 2
    assert parsed.malformed_rows == 0


def test_plain_text_removes_only_known_markup() -> None:
    assert plain_text("a<b>b</b><i>c</i><u>d</u><sup>2</sup><sub>3</sub>") == "abcd23"
    assert plain_text("<math display='block'>x</math>") == "x"
    assert plain_text("one<br>two<br/>three") == "one\ntwo\nthree"
    assert plain_text("x < y and y > z") == "x < y and y > z"
    assert plain_text("<bold>") == "<bold>"
    assert plain_text("&amp; &lt;b&gt;") == "&amp; &lt;b&gt;"
    assert plain_text("a​b") == "a​b"


@given(st.text())
def test_plain_text_is_identity_without_angle_brackets(text: str) -> None:
    assert plain_text(text.replace("<", "")) == text.replace("<", "")


@given(st.text())
def test_plain_text_never_adds_characters(text: str) -> None:
    out = plain_text(text)
    assert len(out) <= len(text) + text.lower().count("<br")


def test_split_ocr_lines_drops_blank_lines_only() -> None:
    assert split_ocr_lines("a\n\n  \n b \nc") == ("a", " b ", "c")
    assert split_ocr_lines("") == ()


def test_spotting_points_use_fractions_of_the_model_input() -> None:
    parsed = parse_spotting(row("A"), stopped_at_limit=False)
    points = spotting_points(parsed.rows[0], 2000, 500)
    assert points[0] == (20.0, 10.0)
    assert points[2] == (220.0, 30.0)


def test_rescale_points_scales_each_axis_and_refuses_empty_frames() -> None:
    assert rescale_points([(10, 20)], (100, 200), (300, 100)) == ((30.0, 10.0),)
    with pytest.raises(ValueError):
        rescale_points([(1, 1)], (0, 10), (10, 10))


def test_box_is_clamped_and_degenerate_boxes_are_none() -> None:
    assert box_of([(-5, -5), (50, 0), (50, 20), (-5, 20)], 40, 10) == (0.0, 0.0, 40.0, 10.0)
    assert box_of([(5, 5), (5, 5), (5, 5), (5, 5)], 40, 10) is None
    assert box_of([(50, 0), (60, 0), (60, 5), (50, 5)], 40, 10) is None
    assert box_of([(0, 0), (math.nan, 0), (1, 1), (0, 1)], 40, 10) is None
    assert box_of([], 40, 10) is None


def test_polygon_keeps_emitted_order_and_clamps() -> None:
    quad = [(0.0, 0.0), (10.0, 0.0), (10.0, 5.0), (0.0, 5.0)]
    assert simple_polygon(quad, 8, 8) == ((0.0, 0.0), (8.0, 0.0), (8.0, 5.0), (0.0, 5.0))
    rotated = [(10.0, 0.0), (10.0, 5.0), (0.0, 5.0), (0.0, 0.0)]
    assert simple_polygon(rotated, 20, 20) == tuple(rotated)


@pytest.mark.parametrize(
    "quad",
    [
        [(0.0, 0.0), (10.0, 5.0), (10.0, 0.0), (0.0, 5.0)],
        [(0.0, 0.0), (5.0, 0.0), (10.0, 0.0), (15.0, 0.0)],
        [(1.0, 1.0)] * 4,
        [(0.0, 0.0), (math.inf, 0.0), (1.0, 1.0), (0.0, 1.0)],
        [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0)],
    ],
)
def test_polygon_rejects_bowtie_flat_nonfinite_and_wrong_arity(
    quad: list[tuple[float, float]],
) -> None:
    assert simple_polygon(quad, 100, 100) is None


def test_polygon_with_clamped_collapse_is_none() -> None:
    assert simple_polygon([(50.0, 0.0), (60.0, 0.0), (60.0, 5.0), (50.0, 5.0)], 40, 10) is None


@given(
    st.lists(
        st.tuples(st.floats(-1e6, 1e6, allow_nan=False), st.floats(-1e6, 1e6, allow_nan=False)),
        min_size=4,
        max_size=4,
    ),
    st.integers(1, 5000),
    st.integers(1, 5000),
)
def test_geometry_is_always_inside_the_canvas(
    points: list[tuple[float, float]], width: int, height: int
) -> None:
    box = box_of(points, width, height)
    if box is not None:
        x1, y1, x2, y2 = box
        assert 0.0 <= x1 < x2 <= width and 0.0 <= y1 < y2 <= height
    polygon = simple_polygon(points, width, height)
    if polygon is not None:
        assert len(polygon) == 4
        assert all(0.0 <= x <= width and 0.0 <= y <= height for x, y in polygon)


@given(st.lists(st.integers(0, 1000), min_size=8, max_size=8), st.text(min_size=1, max_size=20))
def test_grammar_roundtrip_property(values: list[int], text: str) -> None:
    safe = text.replace("\n", " ").replace("\r", " ").replace("<|", "<")
    if not safe.strip() or ocr_text.END_OF_SEQUENCE in safe:
        return
    line = safe + "".join(f"<|LOC_{n}|>" for n in values)
    # Any str.splitlines-only separators other than \n do not split a row.
    parsed = parse_spotting(line, stopped_at_limit=False)
    assert parsed.malformed_rows == 0
    assert parsed.rows[0].text == safe
    assert parsed.rows[0].points == tuple(values)


@given(st.text(max_size=200))
def test_parser_never_raises_and_accounts_for_every_nonblank_line(raw: str) -> None:
    parsed = parse_spotting(raw, stopped_at_limit=False)
    body = raw.removesuffix(ocr_text.END_OF_SEQUENCE)
    nonblank = [line for line in body.split("\n") if line.strip()]
    assert len(parsed.rows) + parsed.malformed_rows == len(nonblank)

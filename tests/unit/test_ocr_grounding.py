"""VLM grounding grammar and its mapping to ``ocr-v1`` results; pure, no model involved."""

from __future__ import annotations

import json
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.ocr_contracts import OcrError
from image_correction.ocr_grounding import GroundingError, parse_grounding
from image_correction.ocr_results import vlm_image_result

ORIGINAL = (200, 100)


def item(text: str = "SALE", box: Any = None) -> dict[str, Any]:
    return {"bbox_2d": [100, 200, 500, 600] if box is None else box, "text_content": text}


def reply(*items: Any) -> str:
    return json.dumps(list(items))


def parse(text: str, *, limit: bool = False) -> Any:
    return parse_grounding(text, stopped_at_limit=limit)


def test_a_list_a_fenced_list_and_a_single_object_parse_alike() -> None:
    plain = parse(reply(item()))
    assert [(r.text, r.box) for r in plain.rows] == [("SALE", (100.0, 200.0, 500.0, 600.0))]
    assert parse("```json\n" + reply(item()) + "\n```").rows == plain.rows
    assert parse(json.dumps(item())).rows == plain.rows
    assert plain.malformed_rows == 0 and not plain.cut


def test_an_empty_list_is_an_answer_but_nothing_else_empty_is() -> None:
    assert parse("[]").rows == ()
    for blank in ("", "   \n", "``` ```"):
        with pytest.raises(GroundingError):
            parse(blank)


@pytest.mark.parametrize(
    "text",
    [
        "no text found",
        '"just a string"',
        "42",
        '[{"bbox_2d": [1, 2, 3, 4], "bbox_2d": [1, 2, 3, 4], "text_content": "a"}]',
        '[{"bbox_2d": [1, 2, 3, NaN], "text_content": "a"}]',
        "[" * 40 + "]" * 40,
    ],
)
def test_a_reply_that_is_not_a_grounding_answer_is_refused(text: str) -> None:
    with pytest.raises(GroundingError):
        parse(text)


def test_a_reply_cut_by_the_token_cap_keeps_its_complete_items() -> None:
    cut = reply(item("A"), item("B"))[:-1] + ', {"bbox_2d": [1, 2'
    kept = parse(cut, limit=True)
    assert [r.text for r in kept.rows] == ["A", "B"] and kept.cut and kept.malformed_rows == 0


def test_a_cut_before_the_first_item_is_an_empty_cut_only_at_the_limit() -> None:
    nothing = parse('[{"bbox_2d": [1, 2', limit=True)
    assert nothing.rows == () and nothing.cut
    with pytest.raises(GroundingError):
        parse('[{"bbox_2d": [1, 2')


def test_broken_json_without_a_limit_is_one_malformed_row() -> None:
    broken = parse(reply(item("A"))[:-1] + ", oops]")
    assert [r.text for r in broken.rows] == ["A"] and broken.malformed_rows == 1


@pytest.mark.parametrize(
    "bad",
    [
        {"bbox_2d": [1, 2, 3, 4]},
        {"text_content": "a"},
        {"bbox_2d": [1, 2, 3], "text_content": "a"},
        {"bbox_2d": [1, 2, 3, True], "text_content": "a"},
        {"bbox_2d": [1, 2, 3, "4"], "text_content": "a"},
        {"bbox_2d": "1,2,3,4", "text_content": "a"},
        {"bbox_2d": [1, 2, 3, 4], "text_content": "   "},
        {"bbox_2d": [1, 2, 3, 4], "text_content": 5},
        "text",
        7,
        None,
    ],
)
def test_an_item_outside_the_grammar_is_counted_and_never_repaired(bad: Any) -> None:
    parsed = parse(reply(item("ok"), bad))
    assert [r.text for r in parsed.rows] == ["ok"] and parsed.malformed_rows == 1


@given(st.text(max_size=200))
def test_arbitrary_text_is_parsed_or_refused_with_the_one_error(text: str) -> None:
    try:
        parsed = parse_grounding(text, stopped_at_limit=False)
    except GroundingError:
        return
    assert all(
        len(row.box) == 4 and row.text.strip() == row.text and row.text for row in parsed.rows
    )


def mapped(text: str, *, scale: float = 1000.0, finish: str = "stop", **kwargs: Any) -> Any:
    return vlm_image_result(
        3,
        original=ORIGINAL,
        reader_input=kwargs.pop("reader_input", (100, 50)),
        frame="stored_pixels",
        raw={"text": text, "finish_reason": finish},
        coordinate_scale=scale,
        max_lines=kwargs.pop("max_lines", 50),
    )


def test_boxes_are_fractions_of_the_sent_image_mapped_to_the_original_pixels() -> None:
    result = mapped(reply(item()))
    line = result.lines[0]
    # 100/1000 of 100 px = 10 px in the sent image, doubled to the 200 px original.
    assert line.box == (20.0, 20.0, 100.0, 60.0)
    assert (line.confidence, line.polygon, line.text) == (None, None, "SALE")
    assert result.index == 3 and result.complete and result.malformed_rows == 0
    assert result.reader_input_size.width == 100 and result.image_size.width == 200


def test_the_coordinate_scale_is_effective() -> None:
    wide = mapped(reply(item(box=[0.1, 0.2, 0.5, 0.6])), scale=1.0)
    assert wide.lines[0].box == (20.0, 20.0, 100.0, 60.0)
    with pytest.raises(OcrError):
        mapped(reply(item()), scale=1.0)  # every value is outside 0..1


def test_values_outside_the_scale_or_without_area_are_malformed_rows() -> None:
    result = mapped(
        reply(
            item("ok"),
            item("high", [0, 0, 1001, 500]),
            item("negative", [-1, 0, 500, 500]),
            item("flat", [500, 0, 500, 500]),
            item("reversed", [600, 0, 500, 500]),
        )
    )
    assert [line.text for line in result.lines] == ["ok"]
    assert result.malformed_rows == 4 and not result.complete and not result.truncated


def test_an_answer_with_only_malformed_items_is_an_error_not_an_empty_success() -> None:
    with pytest.raises(OcrError) as caught:
        mapped(reply(item("flat", [500, 0, 500, 500])))
    assert caught.value.code == "reader_output_invalid"


def test_an_empty_list_is_a_complete_empty_result() -> None:
    result = mapped("[]")
    assert result.lines == () and result.complete and result.text == ""


def test_a_length_stop_is_truncated_and_incomplete() -> None:
    cut = mapped(reply(item("A"), item("B"))[:-1] + ', {"bbox_2d": [1', finish="length")
    assert [line.text for line in cut.lines] == ["A", "B"]
    assert cut.truncated and not cut.complete and cut.malformed_rows == 0
    assert mapped(reply(item("A")), finish="length").truncated


def test_the_line_cap_truncates() -> None:
    result = mapped(reply(*[item(str(n)) for n in range(5)]), max_lines=2)
    assert len(result.lines) == 2 and result.truncated and not result.complete


@pytest.mark.parametrize(
    "raw",
    [
        {"text": "[]"},
        {"text": "[]", "finish_reason": "content_filter"},
        {"text": "[]", "finish_reason": None},
        {"text": 5, "finish_reason": "stop"},
        {"text": "plain words", "finish_reason": "stop"},
        {"text": "[]", "finish_reason": "stop", "extra": 1},
    ],
)
def test_a_malformed_reader_answer_is_refused(raw: dict[str, Any]) -> None:
    with pytest.raises(OcrError) as caught:
        vlm_image_result(
            0,
            original=ORIGINAL,
            reader_input=ORIGINAL,
            frame="stored_pixels",
            raw=raw,
            coordinate_scale=1000.0,
            max_lines=10,
        )
    assert caught.value.code == "reader_output_invalid"

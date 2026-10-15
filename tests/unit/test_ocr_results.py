"""Mapping of raw reader output to ``ocr-v1`` results; pure, no model involved."""

from __future__ import annotations

from typing import Any

import pytest

from image_correction.ocr_contracts import OcrError
from image_correction.ocr_results import paddle_image_result, surya_image_result

ORIGINAL = (200, 100)


def quad(*numbers: int) -> str:
    return "".join(f"<|LOC_{n}|>" for n in numbers)


FULL = quad(100, 100, 500, 100, 500, 500, 100, 500)


def surya(
    raw: dict[str, Any], *, reader_input: tuple[int, int] = ORIGINAL, max_lines: int = 50
) -> Any:
    return surya_image_result(
        0,
        original=ORIGINAL,
        reader_input=reader_input,
        frame="stored_pixels",
        raw=raw,
        max_lines=max_lines,
    )


def surya_line(text: str = "Hello", **overrides: Any) -> dict[str, Any]:
    item = {
        "text": text,
        "confidence": 0.9,
        "polygon": [[10.0, 10.0], [50.0, 10.0], [50.0, 30.0], [10.0, 30.0]],
        "bbox": [10.0, 10.0, 50.0, 30.0],
    }
    item.update(overrides)
    return item


def test_surya_lines_keep_text_confidence_and_geometry() -> None:
    mapped = surya({"input_size": [200, 100], "lines": [surya_line()]})
    first = mapped.lines[0]
    assert (first.text, first.confidence, first.box) == ("Hello", 0.9, (10.0, 10.0, 50.0, 30.0))
    assert first.polygon is not None and mapped.complete and mapped.malformed_rows == 0


def test_surya_geometry_is_rescaled_to_the_original_pixels() -> None:
    mapped = surya({"input_size": [100, 50], "lines": [surya_line()]}, reader_input=(100, 50))
    assert mapped.lines[0].box == (20.0, 20.0, 100.0, 60.0)
    assert mapped.reader_input_size.width == 100 and mapped.image_size.width == 200


def test_surya_blank_lines_are_dropped_but_geometry_failure_keeps_text() -> None:
    off_image = surya_line(
        "kept",
        polygon=[[-50.0, 10.0], [50.0, 10.0], [50.0, 30.0], [-50.0, 30.0]],
        bbox=[-50.0, 10.0, 50.0, 30.0],
    )
    mapped = surya(
        {
            "input_size": [200, 100],
            "lines": [surya_line("  "), off_image, surya_line("", bbox=None)],
        }
    )
    assert [item.text for item in mapped.lines] == ["kept"]
    assert mapped.lines[0].box is not None and mapped.lines[0].box[0] >= 0


def test_surya_line_cap_marks_the_result_truncated() -> None:
    mapped = surya(
        {"input_size": [200, 100], "lines": [surya_line(str(n)) for n in range(5)]}, max_lines=3
    )
    assert len(mapped.lines) == 3 and mapped.truncated and not mapped.complete


@pytest.mark.parametrize(
    "raw",
    [
        {"input_size": [200, 100]},
        {"input_size": [200, 100], "lines": "x"},
        {"input_size": [200, 101], "lines": []},
        {"input_size": [200.0, 100], "lines": []},
        {"input_size": [200, 100], "lines": [{"text": "a"}]},
        {"input_size": [200, 100], "lines": [surya_line(text=5)]},
        {"input_size": [200, 100], "lines": [surya_line(confidence="x")]},
        {
            "input_size": [200, 100],
            "lines": [surya_line(polygon=[[1, 1], [float("nan"), 2], [3, 3], [4, 4]])],
        },
        {"input_size": [200, 100], "lines": [surya_line(bbox=[1, 2, 3])]},
        {"input_size": [200, 100], "lines": [surya_line(confidence=2.0)]},
    ],
)
def test_surya_malformed_output_is_an_error_not_an_empty_success(raw: dict[str, Any]) -> None:
    with pytest.raises(OcrError) as caught:
        surya(raw)
    assert caught.value.code == "reader_output_invalid"


def paddle(task: str, text: str, *, stop: str = "eos", max_lines: int = 50) -> Any:
    return paddle_image_result(
        1,
        original=ORIGINAL,
        reader_input=ORIGINAL,
        frame="oriented_pixels",
        task=task,
        raw={"text": text, "stop": stop, "generated_tokens": 7},
        max_lines=max_lines,
    )


def test_paddle_ocr_splits_lines_without_boxes() -> None:
    mapped = paddle("ocr", "SALE\n50% off</s>")
    assert [item.text for item in mapped.lines] == ["SALE", "50% off"]
    assert all(item.box is None and item.confidence is None for item in mapped.lines)
    assert mapped.complete and mapped.coordinate_frame == "oriented_pixels"


def test_paddle_spotting_maps_rows_to_boxes_inside_the_image() -> None:
    mapped = paddle("spotting", f"SALE{FULL}\nHalf{FULL}</s>")
    assert [item.text for item in mapped.lines] == ["SALE", "Half"]
    assert all(item.box is not None for item in mapped.lines)
    assert mapped.malformed_rows == 0 and mapped.complete


def test_paddle_token_limit_marks_truncated_and_forgives_one_cut_row() -> None:
    mapped = paddle("spotting", f"SALE{FULL}\nHal", stop="token_limit")
    assert mapped.truncated and not mapped.complete
    assert [item.text for item in mapped.lines] == ["SALE"]


def test_paddle_empty_answer_is_a_valid_empty_result_not_absence() -> None:
    mapped = paddle("spotting", "</s>")
    assert mapped.lines == () and mapped.complete


def test_paddle_unparseable_spotting_is_an_error() -> None:
    with pytest.raises(OcrError) as caught:
        paddle("spotting", "this is not a spotting row</s>")
    assert caught.value.code == "reader_output_invalid"


def test_paddle_line_cap_truncates() -> None:
    mapped = paddle("ocr", "a\nb\nc\nd</s>", max_lines=2)
    assert len(mapped.lines) == 2 and mapped.truncated


def test_paddle_markup_tasks_return_raw_text_only() -> None:
    mapped = paddle("table", "| a | b |</s>")
    assert mapped.lines == () and mapped.text == "| a | b |" and mapped.complete


@pytest.mark.parametrize(
    "raw",
    [
        {"text": "a", "stop": "eos"},
        {"text": 1, "stop": "eos", "generated_tokens": 1},
        {"text": "a", "stop": "weird", "generated_tokens": 1},
        {"text": "a", "stop": "eos", "generated_tokens": -1},
        {"text": "a", "stop": "eos", "generated_tokens": True},
    ],
)
def test_paddle_malformed_envelope_is_an_error(raw: dict[str, Any]) -> None:
    with pytest.raises(OcrError):
        paddle_image_result(
            0,
            original=ORIGINAL,
            reader_input=ORIGINAL,
            frame="stored_pixels",
            task="ocr",
            raw=raw,
            max_lines=5,
        )


def test_unknown_task_is_refused() -> None:
    with pytest.raises(OcrError):
        paddle("translate", "x")

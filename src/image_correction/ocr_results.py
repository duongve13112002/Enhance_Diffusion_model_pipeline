"""Turn a reader's raw answer into an ``ocr-v1`` image result.

Workers return what the library produced, in the frame of the image they were given. The
front maps it here, under the rules of ``ocr_text``, so the parsing and geometry code is
tested on a CPU without any model. A malformed answer is an error, never an empty success.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any, Final

from pydantic import ValidationError

from .ocr_contracts import CoordinateFrame, OcrError, OcrImageResult, OcrLine, OcrSize
from .ocr_grounding import GroundingError, parse_grounding
from .ocr_identity import PADDLE_LINE_TASKS, PADDLE_TASK_PROMPTS
from .ocr_text import (
    END_OF_SEQUENCE,
    box_of,
    parse_spotting,
    plain_text,
    rescale_points,
    simple_polygon,
    split_ocr_lines,
    spotting_points,
)

Size = tuple[int, int]
# Protocol-bound: the stop reasons a PaddleOCR-VL worker may report.
STOP_REASONS: Final = frozenset({"eos", "token_limit", "time_limit"})
# Protocol-bound: the OpenAI chat finish reasons that carry a usable text answer.
VLM_FINISH_REASONS: Final = frozenset({"stop", "length"})


def _size(value: object) -> Size:
    if (
        not isinstance(value, Sequence)
        or isinstance(value, str)
        or len(value) != 2
        or any(type(item) is not int or item < 1 for item in value)
    ):
        raise OcrError("reader_output_invalid")
    return value[0], value[1]


def _finite_point(value: object) -> tuple[float, float]:
    if (
        not isinstance(value, Sequence)
        or isinstance(value, str)
        or len(value) != 2
        or any(
            isinstance(item, bool) or not isinstance(item, int | float) or not math.isfinite(item)
            for item in value
        )
    ):
        raise OcrError("reader_output_invalid")
    return float(value[0]), float(value[1])


def _finish(
    index: int,
    original: Size,
    reader_input: Size,
    frame: CoordinateFrame,
    lines: Sequence[OcrLine],
    *,
    complete: bool,
    truncated: bool,
    malformed_rows: int,
) -> OcrImageResult:
    try:
        return OcrImageResult(
            index=index,
            image_size=OcrSize(width=original[0], height=original[1]),
            reader_input_size=OcrSize(width=reader_input[0], height=reader_input[1]),
            coordinate_frame=frame,
            text="\n".join(line.text for line in lines),
            plain_text="\n".join(line.plain_text for line in lines),
            lines=tuple(lines),
            complete=complete,
            truncated=truncated,
            malformed_rows=malformed_rows,
        )
    except ValidationError:
        raise OcrError("reader_output_invalid") from None


def _geometry(
    points: Sequence[tuple[float, float]],
    source: Size,
    original: Size,
    box_points: Sequence[tuple[float, float]] | None = None,
) -> tuple[tuple[float, float, float, float] | None, tuple[tuple[float, float], ...] | None]:
    mapped = rescale_points(points, source, original)
    polygon = simple_polygon(mapped, *original) if len(mapped) == 4 else None
    extent = rescale_points(box_points, source, original) if box_points is not None else mapped
    return box_of(extent, *original), polygon


def surya_image_result(
    index: int,
    *,
    original: Size,
    reader_input: Size,
    frame: CoordinateFrame,
    raw: Mapping[str, Any],
    max_lines: int,
) -> OcrImageResult:
    """Surya lines carry text, confidence, a four-point polygon and a bbox in input pixels."""
    if set(raw) != {"input_size", "lines"} or not isinstance(raw["lines"], list):
        raise OcrError("reader_output_invalid")
    # The worker reports the size Surya actually used; it must be the size we sent.
    if _size(raw["input_size"]) != reader_input:
        raise OcrError("reader_output_invalid")
    lines: list[OcrLine] = []
    truncated = False
    for item in raw["lines"]:
        if not isinstance(item, Mapping) or set(item) != {"text", "confidence", "polygon", "bbox"}:
            raise OcrError("reader_output_invalid")
        text = item["text"]
        if not isinstance(text, str):
            raise OcrError("reader_output_invalid")
        if not text.strip():
            continue
        if len(lines) >= max_lines:
            truncated = True
            break
        confidence = item["confidence"]
        if confidence is not None and (
            isinstance(confidence, bool) or not isinstance(confidence, int | float)
        ):
            raise OcrError("reader_output_invalid")
        polygon_raw, bbox_raw = item["polygon"], item["bbox"]
        points = (
            None
            if polygon_raw is None
            else [_finite_point(point) for point in _sequence(polygon_raw)]
        )
        corners: list[tuple[float, float]] | None = None
        if bbox_raw is not None:
            bbox = _sequence(bbox_raw)
            if len(bbox) != 4:
                raise OcrError("reader_output_invalid")
            x1, y1 = _finite_point(bbox[:2])
            x2, y2 = _finite_point(bbox[2:])
            corners = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
        box = polygon = None
        if points is not None:
            box, polygon = _geometry(points, reader_input, original, corners)
        elif corners is not None:
            box, _ = _geometry(corners, reader_input, original)
        lines.append(
            _line(
                text,
                plain_text(text),
                None if confidence is None else float(confidence),
                box,
                polygon,
            )
        )
    return _finish(
        index,
        original,
        reader_input,
        frame,
        lines,
        complete=not truncated,
        truncated=truncated,
        malformed_rows=0,
    )


def _sequence(value: object) -> Sequence[Any]:
    if not isinstance(value, list):
        raise OcrError("reader_output_invalid")
    return value


def _line(
    text: str,
    plain: str,
    confidence: float | None,
    box: tuple[float, float, float, float] | None,
    polygon: tuple[tuple[float, float], ...] | None,
) -> OcrLine:
    try:
        return OcrLine(text=text, plain_text=plain, confidence=confidence, box=box, polygon=polygon)
    except ValidationError:
        raise OcrError("reader_output_invalid") from None


def paddle_image_result(
    index: int,
    *,
    original: Size,
    reader_input: Size,
    frame: CoordinateFrame,
    task: str,
    raw: Mapping[str, Any],
    max_lines: int,
) -> OcrImageResult:
    """PaddleOCR-VL answers one string; ``ocr`` and ``spotting`` become lines."""
    if task not in PADDLE_TASK_PROMPTS:
        raise OcrError("reader_output_invalid")
    if set(raw) != {"text", "stop", "generated_tokens"}:
        raise OcrError("reader_output_invalid")
    answer, stop, generated = raw["text"], raw["stop"], raw["generated_tokens"]
    if (
        not isinstance(answer, str)
        or stop not in STOP_REASONS
        or type(generated) is not int
        or generated < 0
    ):
        raise OcrError("reader_output_invalid")
    at_limit = stop != "eos"
    lines: list[OcrLine] = []
    malformed = 0
    if task == "spotting":
        parsed = parse_spotting(answer, stopped_at_limit=at_limit)
        malformed = parsed.malformed_rows
        # A cut final row of a limit stop is expected; anything else unparsed is not.
        unexplained = malformed - (1 if at_limit and malformed else 0)
        if not parsed.rows and unexplained > 0:
            raise OcrError("reader_output_invalid")
        for row in parsed.rows:
            box, polygon = _geometry(spotting_points(row, *original), original, original)
            lines.append(_line(row.text, row.text, None, box, polygon))
    elif task == "ocr":
        lines = [
            _line(text, text, None, None, None) for text in split_ocr_lines(_strip_end(answer))
        ]
    else:
        # Table, formula, chart and seal answers are markup, not lines: raw text only.
        return _finish_raw(index, original, reader_input, frame, _strip_end(answer), at_limit)
    truncated = at_limit
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        truncated = True
    return _finish(
        index,
        original,
        reader_input,
        frame,
        lines,
        complete=not truncated and malformed == 0,
        truncated=truncated,
        malformed_rows=malformed,
    )


def vlm_image_result(
    index: int,
    *,
    original: Size,
    reader_input: Size,
    frame: CoordinateFrame,
    raw: Mapping[str, Any],
    coordinate_scale: float,
    max_lines: int,
) -> OcrImageResult:
    """The VLM answers a JSON list of ``bbox_2d`` + ``text_content`` normalized to the scale.

    Each box is read as a fraction of the image the model was sent (``reader_input``) and
    mapped onto the caller's pixels. An item outside ``0..scale`` or without area is counted
    in ``malformed_rows``, never repaired; the VLM reports no confidence and no polygon.
    """
    if set(raw) != {"text", "finish_reason"}:
        raise OcrError("reader_output_invalid")
    answer, finish = raw["text"], raw["finish_reason"]
    if not isinstance(answer, str) or finish not in VLM_FINISH_REASONS:
        raise OcrError("reader_output_invalid")
    at_limit = finish != "stop"
    try:
        parsed = parse_grounding(answer, stopped_at_limit=at_limit)
    except GroundingError:
        raise OcrError("reader_output_invalid") from None
    malformed = parsed.malformed_rows
    lines: list[OcrLine] = []
    for row in parsed.rows:
        x1, y1, x2, y2 = row.box
        if not (all(0.0 <= value <= coordinate_scale for value in row.box) and x1 < x2 and y1 < y2):
            malformed += 1
            continue
        corners = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
        scaled = [
            (x / coordinate_scale * reader_input[0], y / coordinate_scale * reader_input[1])
            for x, y in corners
        ]
        box, _ = _geometry(scaled, reader_input, original)
        if box is None:
            malformed += 1
            continue
        lines.append(_line(row.text, plain_text(row.text), None, box, None))
    if not lines and malformed > 0:
        raise OcrError("reader_output_invalid")
    truncated = at_limit
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        truncated = True
    return _finish(
        index,
        original,
        reader_input,
        frame,
        lines,
        complete=not truncated and malformed == 0,
        truncated=truncated,
        malformed_rows=malformed,
    )


def _strip_end(answer: str) -> str:
    return answer.removesuffix(END_OF_SEQUENCE)


def _finish_raw(
    index: int,
    original: Size,
    reader_input: Size,
    frame: CoordinateFrame,
    text: str,
    at_limit: bool,
) -> OcrImageResult:
    try:
        return OcrImageResult(
            index=index,
            image_size=OcrSize(width=original[0], height=original[1]),
            reader_input_size=OcrSize(width=reader_input[0], height=reader_input[1]),
            coordinate_frame=frame,
            text=text,
            plain_text=text,
            lines=(),
            complete=not at_limit,
            truncated=at_limit,
            malformed_rows=0,
        )
    except ValidationError:
        raise OcrError("reader_output_invalid") from None


def task_returns_lines(task: str) -> bool:
    return task in PADDLE_LINE_TASKS

"""Pure OCR text and geometry rules of ``ocr-v1`` (no I/O, no model, no framework import).

Reader output reaches the service as raw strings or pixel geometry in the reader's own
frame. Everything that turns it into the wire shape lives here so that it is testable
without a GPU and so that no reader-specific parsing sits next to process management.

Rules, each pinned by a test:

* Text is never normalised, folded, filtered by script or re-ordered. ``plain_text`` only
  removes the markup tags Surya itself emits (see ``MARKUP_TAG``); a ``<`` that does not
  open one of those tags, a formula such as ``x < y`` and an entity such as ``&amp;`` stay.
* A Spotting row is ``text`` followed by exactly eight ``<|LOC_n|>`` tokens, ``0 <= n <= 1000``
  (four vertices, x then y). Anything else is a malformed row: counted, never guessed at.
* Geometry is returned in the caller's original pixels. A Spotting coordinate is a fraction
  of the image the model saw, so ``n / 1000 * original_size`` is independent of every resize
  in between; Surya pixels are rescaled by ``original / reader_input``.
* A degenerate or out-of-canvas shape never removes a line: the text is kept and the
  geometry that cannot be trusted becomes ``None``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass

# Artifact-bound: PaddleOCR-VL's vocabulary holds <|LOC_0|> to <|LOC_1000|>; the location
# scale is therefore 1000 and the range is inclusive (the A0 output contains 1000).
SPOTTING_SCALE = 1000
SPOTTING_VERTEX_COUNT = 4
_LOC_TOKEN = re.compile(r"<\|LOC_([0-9]{1,4})\|>")
_ROW = re.compile(r"(?P<text>.*?)(?P<tokens>(?:<\|LOC_[0-9]{1,4}\|>)*)", re.DOTALL)
# Artifact-bound: the model's end-of-sequence text when special tokens are not skipped.
END_OF_SEQUENCE = "</s>"
# Artifact-bound: the tags Surya's recognition postprocessing emits and strips
# (surya/recognition/util.py STRIP_TAGS plus the math wrapper). Only these are removed.
MARKUP_TAG = re.compile(r"</?(?:br|u|del|mark|i|b|sup|sub|math)\b[^<>]*>", re.IGNORECASE)
_BREAK_TAG = re.compile(r"<br\b[^<>]*/?>", re.IGNORECASE)

Point = tuple[float, float]
Box = tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class SpottingRow:
    text: str
    points: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class ParsedSpotting:
    rows: tuple[SpottingRow, ...]
    # The generation hit a token or time limit: the last row may be missing or cut.
    truncated: bool
    malformed_rows: int


def plain_text(text: str) -> str:
    """Remove Surya's markup tags; ``<br>`` becomes a newline. Nothing else changes."""
    return MARKUP_TAG.sub("", _BREAK_TAG.sub("\n", text))


def parse_spotting(raw: str, *, stopped_at_limit: bool) -> ParsedSpotting:
    """Parse a ``Spotting:`` generation under the strict grammar.

    ``raw`` is decoded with special tokens kept. A trailing end-of-sequence marker is
    removed once. A row that does not match the grammar is counted and dropped. When the
    generation stopped at a limit the result is flagged truncated; a final row is kept only
    if it matches the full grammar (a row cut inside its tokens cannot).
    """
    body = raw.removesuffix(END_OF_SEQUENCE)
    rows: list[SpottingRow] = []
    malformed = 0
    for line in body.split("\n"):
        if not line.strip():
            continue
        match = _ROW.fullmatch(line)
        row = None if match is None else _row_from(match["text"], match["tokens"])
        if row is None:
            malformed += 1
        else:
            rows.append(row)
    return ParsedSpotting(tuple(rows), stopped_at_limit, malformed)


def _row_from(text: str, tokens: str) -> SpottingRow | None:
    values = [int(value) for value in _LOC_TOKEN.findall(tokens)]
    if (
        len(values) != 2 * SPOTTING_VERTEX_COUNT
        or any(value > SPOTTING_SCALE for value in values)
        or not text.strip()
        # Special-token-like text inside a row means the grammar was not followed.
        or "<|" in text
        or END_OF_SEQUENCE in text
    ):
        return None
    return SpottingRow(text, tuple(values))


def split_ocr_lines(raw: str) -> tuple[str, ...]:
    """Lines of an ``ocr`` task answer: newline separated, blanks dropped, text verbatim."""
    return tuple(line for line in raw.split("\n") if line.strip())


def spotting_points(row: SpottingRow, width: int, height: int) -> tuple[Point, ...]:
    """Row vertices in original pixels: fractions of the model input, so resize-free."""
    values = row.points
    return tuple(
        (values[i] / SPOTTING_SCALE * width, values[i + 1] / SPOTTING_SCALE * height)
        for i in range(0, len(values), 2)
    )


def rescale_points(
    points: Sequence[Sequence[float]], source: tuple[int, int], target: tuple[int, int]
) -> tuple[Point, ...]:
    """Map points from a ``(width, height)`` frame to another by independent axis scales."""
    (source_w, source_h), (target_w, target_h) = source, target
    if min(source_w, source_h, target_w, target_h) < 1:
        raise ValueError("frame sizes must be positive")
    return tuple((x * target_w / source_w, y * target_h / source_h) for x, y in points)


def _clamp(value: float, upper: int) -> float:
    return min(max(value, 0.0), float(upper))


def clamp_points(points: Sequence[Point], width: int, height: int) -> tuple[Point, ...]:
    return tuple((_clamp(x, width), _clamp(y, height)) for x, y in points)


def box_of(points: Sequence[Point], width: int, height: int) -> Box | None:
    """Axis-aligned extent clamped to the canvas, or ``None`` when it has no area."""
    if not points or any(not (math.isfinite(x) and math.isfinite(y)) for x, y in points):
        return None
    clamped = clamp_points(points, width, height)
    x1 = min(x for x, _ in clamped)
    y1 = min(y for _, y in clamped)
    x2 = max(x for x, _ in clamped)
    y2 = max(y for _, y in clamped)
    return (x1, y1, x2, y2) if x2 > x1 and y2 > y1 else None


def _cross(a: Point, b: Point, c: Point) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _on_segment(a: Point, b: Point, c: Point) -> bool:
    return min(a[0], b[0]) <= c[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= c[1] <= max(a[1], b[1])


def _segments_cross(a: Point, b: Point, c: Point, d: Point) -> bool:
    d1, d2, d3, d4 = _cross(c, d, a), _cross(c, d, b), _cross(a, b, c), _cross(a, b, d)
    if ((d1 > 0 > d2) or (d1 < 0 < d2)) and ((d3 > 0 > d4) or (d3 < 0 < d4)):
        return True
    return (
        (d1 == 0 and _on_segment(c, d, a))
        or (d2 == 0 and _on_segment(c, d, b))
        or (d3 == 0 and _on_segment(a, b, c))
        or (d4 == 0 and _on_segment(a, b, d))
    )


def simple_polygon(points: Sequence[Point], width: int, height: int) -> tuple[Point, ...] | None:
    """The four vertices clamped to the canvas, in emitted order, or ``None``.

    The order is never rewritten. A quad is rejected when it is non-finite, has zero area
    after clamping or its opposite edges cross (a bow-tie), because a mask built from such
    a polygon would not cover the text it names.
    """
    if len(points) != SPOTTING_VERTEX_COUNT or any(
        not (math.isfinite(x) and math.isfinite(y)) for x, y in points
    ):
        return None
    p = clamp_points(points, width, height)
    area = sum(p[i][0] * p[(i + 1) % 4][1] - p[(i + 1) % 4][0] * p[i][1] for i in range(4)) / 2
    if (
        area == 0
        or _segments_cross(p[0], p[1], p[2], p[3])
        or _segments_cross(p[1], p[2], p[3], p[0])
    ):
        return None
    return p

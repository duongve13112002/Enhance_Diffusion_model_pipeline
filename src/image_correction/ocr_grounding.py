"""Parse a VLM's grounded text reply: a JSON list of ``bbox_2d`` and ``text_content`` items.

The grammar is the Qwen-VL OCR convention measured in R3-PHASE-A0 (item b): a JSON list of
``{"bbox_2d": [x1, y1, x2, y2], "text_content": "..."}``, possibly inside a Markdown fence and
possibly cut short by the token cap. Coordinates stay as the model wrote them; mapping them
onto pixels belongs to ``ocr_results`` together with the scale. A reply that is not JSON at
all is refused, and an item that does not fit the grammar is counted, never repaired.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from typing import Any, Final

from .json_depth import JsonDepthError, require_json_depth

# Protocol-bound: the grammar nests list, item and box (three levels); one more is slack.
GROUNDING_JSON_DEPTH: Final = 4
# Protocol-bound: an optional Markdown code fence around the JSON list.
_FENCE: Final = re.compile(r"^```[A-Za-z0-9_-]*[ \t]*\r?\n?|\r?\n?[ \t]*```$")


@dataclass(frozen=True, slots=True)
class GroundedRow:
    text: str
    box: tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class ParsedGrounding:
    rows: tuple[GroundedRow, ...]
    # Items that did not fit the grammar, plus one when the reply was not a single JSON value.
    malformed_rows: int
    # True when only complete leading items could be recovered from a reply cut mid-item.
    cut: bool


class GroundingError(ValueError):
    """The reply is not a grounding answer at all; carries no reply text."""


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(_: str) -> Any:
    raise ValueError("non-finite JSON constant")


def _complete_items(body: str) -> list[Any]:
    """Every complete top-level object of a reply that is not one JSON value."""
    decoder = json.JSONDecoder(object_pairs_hook=_unique_pairs, parse_constant=_reject_constant)
    items: list[Any] = []
    index = body.find("{")
    while index != -1:
        try:
            item, end = decoder.raw_decode(body, index)
        except ValueError:
            index = body.find("{", index + 1)
            continue
        items.append(item)
        index = body.find("{", end)
    return items


def _row(item: object) -> GroundedRow | None:
    if not isinstance(item, dict):
        return None
    text, box = item.get("text_content"), item.get("bbox_2d")
    if not isinstance(text, str) or not text.strip():
        return None
    if (
        not isinstance(box, list)
        or len(box) != 4
        or any(isinstance(v, bool) or not isinstance(v, int | float) for v in box)
    ):
        return None
    numbers = [float(v) for v in box]
    if not all(math.isfinite(v) for v in numbers):
        return None
    return GroundedRow(text.strip(), (numbers[0], numbers[1], numbers[2], numbers[3]))


def parse_grounding(reply: str, *, stopped_at_limit: bool) -> ParsedGrounding:
    """Rows of ``reply``; ``GroundingError`` when it holds no JSON answer.

    ``[]`` is a valid answer (no text). A reply that is not one JSON value falls back to its
    complete top-level objects: expected when the token cap cut it, a malformed row otherwise.
    """
    body = _FENCE.sub("", reply.strip()).strip()
    if not body:
        raise GroundingError("empty reply")
    try:
        require_json_depth(body, max_depth=GROUNDING_JSON_DEPTH)
    except JsonDepthError:
        raise GroundingError("reply nests too deeply") from None
    try:
        parsed = json.loads(body, object_pairs_hook=_unique_pairs, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        items = _complete_items(body)
        if not items:
            if stopped_at_limit and body[0] in "[{":
                # The cap cut the reply before its first item was complete.
                return ParsedGrounding((), 0, True)
            raise GroundingError("reply is not JSON") from None
        cut, extra = stopped_at_limit, 0 if stopped_at_limit else 1
    else:
        if not isinstance(parsed, list | dict):
            raise GroundingError("reply is not a list of items")
        items = parsed if isinstance(parsed, list) else [parsed]
        cut, extra = False, 0
    rows: list[GroundedRow] = []
    malformed = extra
    for item in items:
        row = _row(item)
        if row is None:
            malformed += 1
        else:
            rows.append(row)
    return ParsedGrounding(tuple(rows), malformed, cut)

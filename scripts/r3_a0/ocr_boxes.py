"""R3-PHASE-A0 item b: positions for the text-confirmation page.

Reader boxes come from a reader run that kept per-line boxes (``ocr_readers.py`` ``lines``,
page-relative in ``input_size`` pixels). A candidate or likely misread is located by reader
plus exact text: a box line whose ``reader_lines`` contain the candidate's text for that
reader. A ground-truth line is located where a box line's lenient form contains it (the
scoring rule, per line). Drift compares the re-run with the stored run of the same reader;
it is reported, never applied to the candidate list. Crop windows pad a box by a fraction of
its height, clamp to the image and upscale small crops (never downscale).
"""

from __future__ import annotations

import json
import math
import sys
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import ReaderText, normalize_lenient
from ocr_review import candidate_id, missing_candidates, reader_lines

Box = list[float]


def read_boxed(path: Path) -> dict[str, dict[str, object]]:
    """``image_id -> {input_size, text, lines}`` from an ``ocr_readers.py`` JSONL file."""

    rows: dict[str, dict[str, object]] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(raw)
        if row.get("kind") != "image":
            continue
        if row["image_id"] in rows:
            raise ValueError(f"duplicate reader row {row['image_id']}")
        rows[row["image_id"]] = {
            "input_size": row["input_size"],
            "text": row.get("text") or "",
            "lines": row.get("lines"),
            "error": row.get("error"),
        }
    return rows


def boxes_for_text(lines: Sequence[Mapping[str, object]], text: str) -> list[Box]:
    """Boxes of the reader lines that produced exactly ``text`` (after markup removal)."""

    return [list(line["bbox"]) for line in lines if text in reader_lines(str(line["text"]))]  # type: ignore[call-overload]


def boxes_for_ground_truth(lines: Sequence[Mapping[str, object]], text: str) -> list[Box]:
    """Boxes of the reader lines whose lenient form contains the ground-truth line."""

    form = normalize_lenient(text)
    if not form:
        return []
    return [
        list(line["bbox"])  # type: ignore[call-overload]
        for line in lines
        if form in normalize_lenient("".join(reader_lines(str(line["text"]))))
    ]


def locate(
    rows: Sequence[Mapping[str, object]], boxed: Mapping[str, Mapping[str, Mapping[str, object]]]
) -> list[dict[str, object]]:
    """Per row and reader: ``found`` (with boxes in that run's ``input_size`` pixels),
    ``not_reproduced`` (the re-run of that reader no longer returns the text) or ``no_boxes``
    (no box run for that reader)."""

    located = []
    for row in rows:
        image_id = str(row["image_id"])
        readers: dict[str, dict[str, object]] = {}
        for reader, text in row["readers"].items():  # type: ignore[union-attr]
            record = boxed.get(reader, {}).get(image_id)
            if record is None or record["lines"] is None:
                readers[reader] = {"text": text, "status": "no_boxes", "boxes": []}
                continue
            boxes = boxes_for_text(record["lines"], str(text))  # type: ignore[arg-type]
            readers[reader] = {
                "text": text,
                "status": "found" if boxes else "not_reproduced",
                "boxes": boxes,
                "input_size": record["input_size"],  # the pixel space of ``boxes``
            }
        located.append(
            {"image_id": image_id, "lenient_form": row["lenient_form"], "readers": readers}
        )
    return located


def drift(
    ground_truth: Mapping[str, object],
    reader: str,
    stored: Mapping[str, ReaderText],
    rerun: Mapping[str, Mapping[str, object]],
    misread_similarity: float,
    listed: Collection[str],
    *,
    unverifiable: Collection[str] = (),
) -> dict[str, object]:
    """Reader lines lost or gained between the stored run and the re-run, and the candidate
    rows the gained lines alone would give (``already_listed`` when another reader's line
    put the same candidate on the page). Reported only."""

    lost, gained = [], []
    changed: list[str] = []
    gained_text: dict[str, str] = {}
    image_ids = {*stored, *rerun, *unverifiable}
    for image_id in sorted(image_ids.difference(unverifiable)):
        original = stored.get(image_id, "")
        latest = str(rerun.get(image_id, {}).get("text", ""))
        old_text = "\n".join(original) if isinstance(original, tuple) else original
        if old_text != latest:
            changed.append(image_id)
        before = reader_lines(original)
        after = reader_lines(latest)
        lost += [{"image_id": image_id, "text": t} for t in before if t not in after]
        new = [t for t in after if t not in before]
        gained += [{"image_id": image_id, "text": t} for t in new]
        if new:
            gained_text[image_id] = "\n".join(new)
    new_rows, new_misreads = missing_candidates(
        ground_truth, {reader: gained_text}, misread_similarity
    )
    for row in new_rows + new_misreads:
        row["already_listed"] = candidate_id(row) in listed
    return {
        "reader": reader,
        "images_compared_or_unverifiable": len(image_ids),
        "unverifiable_images": sorted(set(unverifiable)),
        "images_with_changed_text": changed,
        "lost_lines": lost,
        "gained_lines": gained,
        "gained_candidates": new_rows,
        "gained_misreads": new_misreads,
    }


def scale_box(box: Box, input_size: Sequence[int], image_size: Sequence[int]) -> Box:
    """A box in reader-input pixels mapped to the original image's pixels."""

    sx, sy = image_size[0] / input_size[0], image_size[1] / input_size[1]
    return [box[0] * sx, box[1] * sy, box[2] * sx, box[3] * sy]


def crop_window(
    box: Box, image_size: Sequence[int], padding: float, min_height: int, max_scale: float
) -> tuple[tuple[int, int, int, int], float]:
    """Integer crop window around ``box`` (padded by ``padding`` x box height on every side,
    clamped to the image) and the upscale factor that brings it to ``min_height`` px, capped
    at ``max_scale`` and never below 1."""

    width, height = image_size
    x0, y0, x1, y1 = box
    if x1 < x0 or y1 < y0:
        raise ValueError(f"malformed box {box}")
    pad = padding * max(y1 - y0, 1.0)
    left, top = max(0, math.floor(x0 - pad)), max(0, math.floor(y0 - pad))
    right, bottom = min(width, math.ceil(x1 + pad)), min(height, math.ceil(y1 + pad))
    if right <= left or bottom <= top:
        raise ValueError(f"box {box} lies outside the {width}x{height} image")
    scale = min(max_scale, max(1.0, min_height / (bottom - top)))
    return (left, top, right, bottom), scale


def crop_image(image, window: tuple[int, int, int, int], scale: float):  # PIL.Image in and out
    from PIL import Image

    crop = image.crop(window)
    if scale > 1:
        size = (max(1, round(crop.width * scale)), max(1, round(crop.height * scale)))
        crop = crop.resize(size, Image.Resampling.LANCZOS)
    return crop

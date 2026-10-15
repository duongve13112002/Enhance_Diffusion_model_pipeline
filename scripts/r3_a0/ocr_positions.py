"""R3-PHASE-A0 item b: text positions from PaddleOCR-VL ``Spotting:`` and VLM grounding output.

Spotting (PaddleOCR-VL 1.6, raw decode): one line per text line, the text followed by exactly
eight ``<|LOC_n|>`` tokens, the corners top-left, top-right, bottom-right, bottom-left as
``x, y`` pairs normalized to ``0..scale`` (scale 1000; PaddleOCR-VL-1.5 paper arXiv
2601.21957 §2.2.2; observed in ``runs/r3-phase-a0/b5-20261015-130715/paddle-spotting.jsonl``),
ended by ``</s>``. Grounding (Qwen3-VL OCR cookbook convention, assumed for Qwen3.5 and checked
against Surya boxes): a JSON list of ``{"bbox_2d": [x1, y1, x2, y2], "text_content": ...}``,
normalized to ``0..scale``, possibly inside a fenced block and cut short by the token cap.
Both map normalized coordinates onto the reader's ``input_size`` (the image the reader was
given); a malformed segment is rejected with a reason, never repaired.

``spotting``: Spotting JSONL -> a boxed JSONL in the ``ocr_readers.py`` row shape. ``compare``:
boxes of the same ground-truth lines from two boxed runs (IoU, centre distance).
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import load_json, normalize_lenient, require_inside, sha256_file
from ocr_boxes import boxes_for_ground_truth, read_boxed, scale_box
from ocr_review import similarity

Box = list[float]
# protocol-bound: the PaddleOCR-VL location token and end-of-sequence marker (tokenizer)
_LOC = re.compile(r"<\|LOC_(\d+)\|>")
_SPOTTING_LINE = re.compile(r"^(?P<text>.*?)(?P<locs>(?:<\|LOC_\d+\|>){8})$", re.DOTALL)
_END = "</s>"
_FENCE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")


def _line(text: str, points: list[tuple[float, float]]) -> dict[str, object]:
    xs, ys = [x for x, _ in points], [y for _, y in points]
    return {
        "text": text,
        "polygon": [[round(x, 2), round(y, 2)] for x, y in points],
        "bbox": [round(min(xs), 2), round(min(ys), 2), round(max(xs), 2), round(max(ys), 2)],
        "confidence": None,  # neither format reports one
    }


def _check_values(values: Sequence[float], scale: float) -> str | None:
    if any(not math.isfinite(v) or v < 0 or v > scale for v in values):
        return f"coordinate outside 0..{scale:g}"
    return None


def parse_spotting(
    raw: str, input_size: Sequence[int], scale: float
) -> tuple[list[dict[str, object]], list[dict[str, str]]]:
    """Spotting lines in ``input_size`` pixels, and the rejected segments with reasons."""

    width, height = input_size
    body = raw.strip()
    if body.endswith(_END):
        body = body[: -len(_END)]
    lines: list[dict[str, object]] = []
    rejected: list[dict[str, str]] = []
    for segment in body.split("\n"):
        if not segment.strip():
            continue
        match = _SPOTTING_LINE.match(segment.strip())
        if match is None or _LOC.search(match["text"]):
            count = len(_LOC.findall(segment))
            reason = f"{count} location tokens; need exactly 8, all after the text"
            rejected.append({"segment": segment, "reason": reason})
            continue
        text = match["text"].strip()
        values = [float(v) for v in _LOC.findall(match["locs"])]
        reason = _check_values(values, scale)
        if reason is None and not text:
            reason = "no text before the location tokens"
        points = [
            (values[i] / scale * width, values[i + 1] / scale * height) for i in range(0, 8, 2)
        ]
        if reason is None and (len({x for x, _ in points}) < 2 or len({y for _, y in points}) < 2):
            reason = "degenerate box (zero width or height)"
        if reason is not None:
            rejected.append({"segment": segment, "reason": reason})
            continue
        lines.append(_line(text, points))
    return lines, rejected


def _json_items(reply: str) -> list[object]:
    """The JSON list in ``reply``; when it does not parse (cut by the token cap), every
    complete top-level object that does."""

    body = _FENCE.sub("", reply.strip())
    try:
        parsed = json.loads(body)
        return parsed if isinstance(parsed, list) else [parsed]
    except json.JSONDecodeError:
        pass
    decoder, items, index = json.JSONDecoder(), [], body.find("{")
    while index != -1:
        try:
            item, end = decoder.raw_decode(body, index)
        except json.JSONDecodeError:
            index = body.find("{", index + 1)
            continue
        items.append(item)
        index = body.find("{", end)
    return items


def parse_grounding(
    reply: str, input_size: Sequence[int], scale: float
) -> tuple[list[dict[str, object]], list[dict[str, str]]]:
    """Grounding lines (``bbox_2d`` + ``text_content``) in ``input_size`` pixels, and the
    rejected items with reasons."""

    width, height = input_size
    lines: list[dict[str, object]] = []
    rejected: list[dict[str, str]] = []
    for item in _json_items(reply):
        shown = json.dumps(item, ensure_ascii=False)
        box = item.get("bbox_2d") if isinstance(item, dict) else None
        text = item.get("text_content") if isinstance(item, dict) else None
        if not isinstance(text, str) or not text.strip():
            rejected.append({"segment": shown, "reason": "no text_content"})
            continue
        if (
            not isinstance(box, list)
            or len(box) != 4
            or not all(isinstance(v, int | float) and not isinstance(v, bool) for v in box)
        ):
            rejected.append({"segment": shown, "reason": "bbox_2d is not four numbers"})
            continue
        reason = _check_values(box, scale)
        if reason is None and (box[2] <= box[0] or box[3] <= box[1]):
            reason = "degenerate box (x2 <= x1 or y2 <= y1)"
        if reason is not None:
            rejected.append({"segment": shown, "reason": reason})
            continue
        x1, y1 = box[0] / scale * width, box[1] / scale * height
        x2, y2 = box[2] / scale * width, box[3] / scale * height
        lines.append(_line(text.strip(), [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]))
    return lines, rejected


def best_match(
    text: str, lines: Sequence[Mapping[str, object]], threshold: float
) -> dict[str, object]:
    """The one line whose lenient form is most similar to ``text``: ``matched`` when that
    similarity reaches ``threshold`` and no other line ties it, else ``unmatched`` or
    ``ambiguous`` (the best score is reported either way)."""

    form = normalize_lenient(text)
    scored = sorted(
        (
            (similarity(form, normalize_lenient(str(line["text"]))), i)
            for i, line in enumerate(lines)
        ),
        reverse=True,
    )
    if not form or not scored:
        return {"status": "unmatched", "score": 0.0}
    score, index = scored[0]
    result = {"score": round(score, 3), "line_text": lines[index]["text"]}
    if score < threshold:
        return {"status": "unmatched", **result}
    if len(scored) > 1 and scored[1][0] == score:
        return {"status": "ambiguous", **result}
    return {"status": "matched", "box": list(lines[index]["bbox"]), **result}  # type: ignore[call-overload]


def locate_fuzzy(
    located: Sequence[Mapping[str, object]],
    positions: Mapping[str, tuple[str, Mapping[str, Mapping[str, object]]]],
    threshold: float,
) -> list[dict[str, object]]:
    """``ocr_boxes.locate`` output with each ``no_boxes`` entry of a reader that has a
    position run (``reader -> (label, boxed rows)``) matched by ``best_match``: ``matched``
    gives one box and its label; otherwise the entry stays ``no_boxes`` with the attempt."""

    out = []
    for entry in located:
        readers = {}
        for reader, place in entry["readers"].items():  # type: ignore[union-attr]
            place = dict(place)
            label, rows = positions.get(reader, ("", {}))
            record = rows.get(str(entry["image_id"]))
            if place["status"] == "no_boxes" and record and record["lines"]:
                attempt = best_match(str(place["text"]), record["lines"], threshold)  # type: ignore[arg-type]
                if attempt["status"] == "matched":
                    place.update(
                        status="matched",
                        boxes=[attempt.pop("box")],
                        input_size=record["input_size"],
                        label=label,
                    )
                place["fuzzy"] = attempt
            readers[reader] = place
        out.append({**entry, "readers": readers})
    return out


def iou(a: Box, b: Box) -> float:
    width = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    height = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = width * height
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def centre_distance(a: Box, b: Box) -> float:
    return math.dist(((a[0] + a[2]) / 2, (a[1] + a[3]) / 2), ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2))


def compare_boxes(
    ground_truth: Mapping[str, object],
    reference: Mapping[str, Mapping[str, object]],
    candidate: Mapping[str, Mapping[str, object]],
) -> dict[str, object]:
    """Per scored ground-truth line located by both runs (``boxes_for_ground_truth``): the
    best-IoU pair of boxes in the reference run's ``input_size`` pixels and its centre
    distance, also as a fraction of that image's diagonal."""

    pairs: list[dict[str, object]] = []
    counts = {"reference_only": 0, "candidate_only": 0, "neither": 0}
    for image in ground_truth["images"]:  # type: ignore[union-attr]
        image_id = image["image_id"]
        size = (reference.get(image_id) or {}).get("input_size")
        for line in image["lines"]:
            if "certain" not in (line["lenient"], line["strict"]):
                continue
            found = []
            for run in (reference, candidate):
                record = run.get(image_id)
                lines = record["lines"] if record else None
                found.append(
                    [
                        scale_box(box, record["input_size"], size)  # type: ignore[index, arg-type]
                        for box in boxes_for_ground_truth(lines, line["text"])
                    ]
                    if lines and size
                    else []
                )
            if not found[0] or not found[1]:
                key = (
                    "neither"
                    if not any(found)
                    else ("reference_only" if found[0] else "candidate_only")
                )
                counts[key] += 1
                continue
            score, a, b = max((iou(a, b), a, b) for a in found[0] for b in found[1])
            distance = centre_distance(a, b)
            pairs.append(
                {
                    "image_id": image_id,
                    "text": line["text"],
                    "iou": round(score, 3),
                    "centre_distance_px": round(distance, 1),
                    "centre_distance_diag": round(distance / math.hypot(*size), 4),  # type: ignore[misc]
                    "reference_box": [round(v, 1) for v in a],
                    "candidate_box": [round(v, 1) for v in b],
                }
            )
    ious = [float(p["iou"]) for p in pairs]  # type: ignore[arg-type]
    return {
        "lines_in_both": len(pairs),
        **counts,
        "median_iou": round(statistics.median(ious), 3) if ious else None,
        "iou_at_least_0_5": sum(v >= 0.5 for v in ious),
        "median_centre_distance_diag": (
            round(statistics.median(float(p["centre_distance_diag"]) for p in pairs), 4)  # type: ignore[arg-type]
            if pairs
            else None
        ),
        "pairs": pairs,
    }


def convert_spotting(path: Path, scale: float) -> list[dict[str, object]]:
    """Rows of a raw Spotting JSONL with parsed ``lines`` and the joined line text."""

    rows = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(raw)
        if row.get("kind") == "image" and not row.get("error"):
            lines, rejected = parse_spotting(str(row["text"] or ""), row["input_size"], scale)
            row = {
                **row,
                "raw_text": row["text"],
                "text": "\n".join(str(line["text"]) for line in lines),
                "lines": lines,
                "rejected": rejected,
            }
        rows.append(row)
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    spotting = commands.add_parser("spotting", help="raw Spotting JSONL -> boxed JSONL")
    compare = commands.add_parser("compare", help="box agreement of two boxed runs")
    for sub in (spotting, compare):
        sub.add_argument("--project-root", type=Path, required=True)
        sub.add_argument("--output", type=Path, required=True)
    spotting.add_argument("--input", type=Path, required=True)
    spotting.add_argument("--scale", type=float, required=True, help="LOC value range (1000)")
    compare.add_argument("--ground-truth", type=Path, required=True)
    compare.add_argument("--reference", type=Path, required=True, help="boxed run, e.g. Surya")
    compare.add_argument("--candidate", type=Path, required=True, help="boxed run to measure")
    args = parser.parse_args(argv)
    root = args.project_root.resolve(strict=True)
    output = require_inside(root, args.output)
    if output.exists():
        raise SystemExit(f"{output} exists; outputs are never overwritten")
    if args.command == "spotting":
        if args.scale <= 0:
            parser.error("--scale must be positive")
        source = require_inside(root, args.input)
        rows = convert_spotting(source, args.scale)
        for row in rows:
            if row.get("kind") == "header":
                row["positions_from"] = {"file": str(source), "sha256": sha256_file(source)}
                row["scale"] = args.scale
        output.write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
            "utf-8",
            newline="\n",
        )
        for row in rows:
            if row.get("kind") == "image":
                print(
                    row["image_id"],
                    len(row.get("lines") or []),
                    "lines",
                    len(row.get("rejected") or []),
                    "rejected",
                )
        return 0
    gt_path = require_inside(root, args.ground_truth)
    reference, candidate = (
        require_inside(root, args.reference),
        require_inside(root, args.candidate),
    )
    report = {
        "ground_truth_sha256": sha256_file(gt_path),
        "reference_sha256": sha256_file(reference),
        "candidate_sha256": sha256_file(candidate),
        **compare_boxes(load_json(gt_path), read_boxed(reference), read_boxed(candidate)),  # type: ignore[arg-type]
    }
    output.write_text(
        json.dumps(report, indent=1, ensure_ascii=False) + "\n", "utf-8", newline="\n"
    )
    print({k: v for k, v in report.items() if k != "pairs"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

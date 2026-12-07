"""R3-PHASE-A0 item b: score reader outputs against the hand-checked ground truth.

Line recall over the ground-truth lines marked ``certain`` in each mode (decision 347:
``lenient`` ignores diacritics, case, spacing and punctuation; ``strict`` is exact after NFC).
A reader result is never user judgement; uncertain lines go to the label page instead.
Matching is one-to-one and by text only (``common.match_lines``): each reader line, or minimal
run of lines, credits at most one ground-truth line, greedily by similarity, so one reading of
a repeated watermark counts once. Boxes are not used because Paddle and the VLM text run have
none and every reader is scored by the same rule. ``repeated_pattern`` lines (scored only in the
with-flagged view) count once per distinct text per image, never per copy; reader lines output
more than once are listed per reader as a reliability note (``repeated_output_lines``).
Input: one or more reader JSONL files (``ocr_readers.py`` or ``vlm_judge_reader.py``).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TypedDict

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (
    VLM_READER_FORMAT,
    ReaderText,
    decode_vlm_transcription,
    load_json,
    repeated_reader_lines,
    require_inside,
    score_reader,
    sha256_file,
)


class ReaderFacts(TypedDict):
    file_sha256: str
    images_with_text: int
    errors: int
    seconds_total: float
    seconds_max: float | None
    unverifiable_images: list[str]
    no_text_images: list[str]


def read_outputs(path: Path) -> tuple[dict[str, ReaderText], ReaderFacts]:
    """Return each verified transcription and the disposition of the other image records."""

    outputs: dict[str, ReaderText] = {}
    unverifiable: list[str] = []
    no_text: list[str] = []
    seen: set[str] = set()
    errors = 0
    seconds: list[float] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(raw)
        if row.get("kind") != "image":
            continue
        image_id = row["image_id"]
        if image_id in seen:
            raise ValueError(f"duplicate OCR reader evidence for {image_id!r}")
        seen.add(image_id)
        if row.get("error"):
            errors += 1
            unverifiable.append(image_id)
            continue
        if row.get("seconds") is not None:
            seconds.append(float(row["seconds"]))
        if "reader_format" in row or "transcription" in row:
            lines = decode_vlm_transcription(row.get("reply"), row.get("finish_reason"))
            if (
                row.get("reader_format") != VLM_READER_FORMAT
                or lines is None
                or lines != row.get("transcription")
            ):
                unverifiable.append(image_id)
            elif lines:
                outputs[image_id] = tuple(lines)
            else:
                no_text.append(image_id)
            continue
        text = row.get("text")
        stripped = text.strip() if isinstance(text, str) else None
        # Only the unversioned VLM writer stored the same response in both text and reply.
        # Its exact historical sentinel could also have been a real transcription (decision 897).
        if "reply" in row and (not stripped or row["reply"] != text or stripped == "NONE"):
            unverifiable.append(image_id)
        elif stripped:
            outputs[image_id] = text
        elif isinstance(text, str):
            no_text.append(image_id)
        else:
            unverifiable.append(image_id)
    facts: ReaderFacts = {
        "file_sha256": sha256_file(path),
        "images_with_text": len(outputs),
        "errors": errors,
        "seconds_total": round(sum(seconds), 3),
        "seconds_max": max(seconds, default=None),
        "unverifiable_images": sorted(unverifiable),
        "no_text_images": sorted(no_text),
    }
    return outputs, facts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument(
        "--reader", nargs=2, action="append", metavar=("NAME", "JSONL"), required=True
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    root = args.project_root.resolve(strict=True)
    gt_path = require_inside(root, args.ground_truth)
    gt = load_json(gt_path)
    report: dict[str, object] = {
        "ground_truth_sha256": sha256_file(gt_path),
        "matching": "one-to-one by text, greedy by similarity (common.match_lines); "
        "repeated_pattern lines once per distinct text per image (common.scoring_units)",
        "readers": {},
    }
    for name, raw_path in args.reader:
        outputs, facts = read_outputs(require_inside(root, Path(raw_path)))
        report["readers"][name] = {  # type: ignore[index]
            **facts,
            # reliability note, not a score: a decode loop repeats one line many times
            "repeated_output_lines": [
                {"image_id": image_id, **row}
                for image_id, text in sorted(outputs.items())
                for row in repeated_reader_lines(text)
            ],
            **{
                mode: score_reader(
                    gt,
                    outputs,
                    mode,
                    unverifiable=facts["unverifiable_images"],
                    no_text=facts["no_text_images"],
                )
                for mode in ("lenient", "strict")
            },
        }
    output = require_inside(root, args.output)
    output.write_text(
        json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n"
    )
    for name, scored in report["readers"].items():  # type: ignore[union-attr]
        print(
            name,
            "lenient",
            f"{scored['lenient']['found']}/{scored['lenient']['scored_lines']}",
            "strict",
            f"{scored['strict']['found']}/{scored['strict']['scored_lines']}",
            "errors",
            scored["errors"],
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

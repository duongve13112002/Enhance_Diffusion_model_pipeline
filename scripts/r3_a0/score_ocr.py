"""R3-PHASE-A0 item b: score reader outputs against the hand-checked ground truth.

Line recall over the ground-truth lines marked ``certain`` in each mode (decision 347:
``lenient`` ignores diacritics, case, spacing and punctuation; ``strict`` is exact after NFC).
A reader result is never user judgement; uncertain lines go to the label page instead.
Input: one or more reader JSONL files (``ocr_readers.py`` or ``vlm_judge_reader.py``).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import load_json, require_inside, score_reader, sha256_file


def read_outputs(path: Path) -> tuple[dict[str, str], dict[str, object]]:
    """Return ``image_id -> text`` (errors and empty text omitted) and run facts."""

    outputs: dict[str, str] = {}
    errors = 0
    seconds: list[float] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(raw)
        if row.get("kind") != "image":
            continue
        if row.get("error"):
            errors += 1
            continue
        if row.get("seconds") is not None:
            seconds.append(float(row["seconds"]))
        if row.get("text"):
            outputs[row["image_id"]] = row["text"]
    facts = {
        "file_sha256": sha256_file(path),
        "images_with_text": len(outputs),
        "errors": errors,
        "seconds_total": round(sum(seconds), 3),
        "seconds_max": max(seconds, default=None),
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
    report: dict[str, object] = {"ground_truth_sha256": sha256_file(gt_path), "readers": {}}
    for name, raw_path in args.reader:
        outputs, facts = read_outputs(require_inside(root, Path(raw_path)))
        report["readers"][name] = {  # type: ignore[index]
            **facts,
            "lenient": score_reader(gt, outputs, "lenient"),
            "strict": score_reader(gt, outputs, "strict"),
        }
    output = require_inside(root, args.output)
    output.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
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

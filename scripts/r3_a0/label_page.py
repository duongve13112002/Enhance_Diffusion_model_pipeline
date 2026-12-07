"""R3-PHASE-A0 items a and b: a static label page for the user (PM answers 1 and 2).

One section per GPU-round image (prompt, every frozen rubric requirement plus the quality
question, each with pass / fail / unsure) and one per uncertain OCR ground-truth line
(agent reading, note, and correct / wrong (with the right text) / illegible). Judge and
reader answers are deliberately absent so they cannot steer the user. Images are linked by
relative path, never copied. A button saves the labels as JSON; nothing is sent anywhere.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import sys
from pathlib import Path
from typing import Any

from image_correction.judging_evidence import PART_A_LABEL_SCHEMA, part_a_display_digest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import load_json, require_inside, sha256_file

QUALITY_KEY = "quality"


def rel_link(page_dir: Path, target: Path) -> str:
    """URL-style relative link from the page directory to an image inside the root."""

    return Path(os.path.relpath(target, page_dir)).as_posix()


def figure(image_id: str, link: str) -> str:
    """Heading plus the image, linked by relative path (opens full size in a new tab)."""

    name, href = html.escape(image_id), html.escape(link)
    return f'<h3>{name}</h3><a href="{href}" target="_blank"><img src="{href}" alt="{name}"></a>'


def radio_group(name: str, values: tuple[str, ...]) -> str:
    return " ".join(
        f'<label><input type="radio" name="{html.escape(name)}" value="{value}"> {value}</label>'
        for value in values
    )


def judge_rows(rubric: dict[str, Any], root: Path, page_dir: Path) -> list[str]:
    sections = []
    for image in rubric["images"]:
        case = rubric["cases"][image["case"]]
        path = require_inside(root, root / image["path"])
        if not path.is_file():
            raise FileNotFoundError(path)
        prefix = "a|" + image["image_id"] + "|"
        answers = ("pass", "fail", "unsure")
        items = [
            f"<tr><td>{html.escape(text)}</td>"
            f"<td>{radio_group(prefix + str(index), answers)}</td></tr>"
            for index, text in enumerate(case["requirements"])
        ]
        items.append(
            "<tr><td><i>no major visual defect (quality)</i></td>"
            f"<td>{radio_group(prefix + QUALITY_KEY, answers)}</td></tr>"
        )
        sections.append(
            f"<section>{figure(image['image_id'], rel_link(page_dir, path))}"
            f"<p><b>Prompt:</b> {html.escape(case['prompt'])}</p>"
            f"<table>{''.join(items)}</table></section>"
        )
    return sections


def ocr_rows(ground_truth: dict[str, Any], root: Path, page_dir: Path) -> list[str]:
    image_root = require_inside(root, root / ground_truth["image_root"])
    sections = []
    for image in ground_truth["images"]:
        uncertain = [
            (index, line)
            for index, line in enumerate(image["lines"])
            if "uncertain" in (line["lenient"], line["strict"])
        ]
        if not uncertain:
            continue
        path = require_inside(root, image_root / image["path"])
        if not path.is_file():
            raise FileNotFoundError(path)
        rows = []
        for index, line in uncertain:
            key = f"b|{image['image_id']}|{index}"
            modes = ", ".join(mode for mode in ("lenient", "strict") if line[mode] == "uncertain")
            rows.append(
                f"<tr><td><code>{html.escape(line['text'])}</code><br>"
                f"<small>uncertain in: {modes}; {html.escape(line.get('note', ''))}</small></td>"
                f"<td>{radio_group(key, ('correct', 'wrong', 'illegible'))}<br>"
                f'<input type="text" name="{html.escape(key)}|text" '
                'placeholder="right text if wrong" size="40"></td></tr>'
            )
        sections.append(
            f"<section>{figure(image['image_id'], rel_link(page_dir, path))}"
            f"<table>{''.join(rows)}</table></section>"
        )
    return sections


SCRIPT = """
function saveLabels() {
  const out = {schema: SCHEMA, rubric_sha256: RUBRIC, ground_truth_sha256: GT,
               display_digest: DISPLAY,
               saved_at: new Date().toISOString(), labels: {}};
  for (const el of document.querySelectorAll("input")) {
    if ((el.type === "radio" && el.checked) || (el.type === "text" && el.value.trim())) {
      out.labels[el.name] = el.type === "text" ? el.value.trim() : el.value;
    }
  }
  const blob = new Blob([JSON.stringify(out, null, 1)], {type: "application/json"});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "r3-a0-user-labels.json";
  a.click();
}
"""

STYLE = (
    "body{font-family:sans-serif;max-width:1100px;margin:auto}img{max-width:520px;max-height:520px}"
    "section{border-top:1px solid #999;padding:8px 0}td{padding:3px 8px;vertical-align:top}"
    "button{position:sticky;top:4px;font-size:1.1em}"
)


def build_page(
    rubric: dict[str, Any],
    ground_truth: dict[str, Any],
    rubric_sha: str,
    gt_sha: str,
    root: Path,
    page_dir: Path,
) -> str:
    display = part_a_display_digest(root, rubric_sha, rubric["images"])
    judge = judge_rows(rubric, root, page_dir)
    ocr = ocr_rows(ground_truth, root, page_dir)
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f"<title>R3-PHASE-A0 labels</title><style>{STYLE}</style></head><body>"
        "<h1>R3-PHASE-A0: your labels</h1>"
        "<p>Part A: for each image, answer every requirement (pass, fail or unsure) and the "
        "quality question. Part B: say whether the agent's reading of each uncertain text line "
        "is right. Unanswered rows stay unlabelled. Press the button to save a JSON file, then "
        "hand it to the PM.</p>"
        '<button onclick="saveLabels()">Save labels (JSON)</button>'
        f"<h2>Part A: {len(judge)} images</h2>{''.join(judge)}"
        f"<h2>Part B: {len(ocr)} images with uncertain text</h2>{''.join(ocr)}"
        f"<script>const RUBRIC={json.dumps(rubric_sha)};const GT={json.dumps(gt_sha)};"
        f"const SCHEMA={json.dumps(PART_A_LABEL_SCHEMA)};const DISPLAY={json.dumps(display)};"
        f"{SCRIPT}</script>"
        "</body></html>"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--rubric", type=Path, required=True)
    parser.add_argument("--rubric-sha256", required=True)
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--ground-truth-sha256", required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    root = args.project_root.resolve(strict=True)
    rubric_path = require_inside(root, args.rubric)
    gt_path = require_inside(root, args.ground_truth)
    for path, expected in ((rubric_path, args.rubric_sha256), (gt_path, args.ground_truth_sha256)):
        if sha256_file(path) != expected:
            raise SystemExit(f"{path.name} does not match its frozen sha256")
    page_dir = require_inside(root, args.out_dir)
    rubric, ground_truth = load_json(rubric_path), load_json(gt_path)
    if not isinstance(rubric, dict) or not isinstance(ground_truth, dict):
        raise SystemExit("the rubric and ground truth must be objects")
    page = build_page(
        rubric, ground_truth, args.rubric_sha256, args.ground_truth_sha256, root, page_dir
    )
    page_dir.mkdir(parents=True, exist_ok=False)
    (page_dir / "index.html").write_text(page, encoding="utf-8", newline="\n")
    print(page_dir / "index.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

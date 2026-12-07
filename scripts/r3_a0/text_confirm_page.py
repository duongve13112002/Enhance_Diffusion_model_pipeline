"""R3-PHASE-A0 item b: a static page where the user confirms the missing-text candidates.

``page``: one card per ground-truth text image (images with candidates first). Left: the image
(copied into the page folder after its sha256 is checked) with numbered candidate boxes, the
boxes of v2 lines a reader matched (another colour) and dashed likely-misread boxes; clicking
it opens the image full size. Right: the v2 lines read-only, each candidate with an enlarged
crop of its box beside present / absent / unsure and an optional corrected text, collapsed
likely misreads, and one free missing-text field. Clicking a candidate highlights its boxes.
Positions come from ``--boxed-reader`` runs (``ocr_boxes.py``); a reader row without boxes
is placed from its ``--position-reader`` run (another setting of that reader: PaddleOCR-VL
Spotting, VLM grounding) only when one line there matches it at ``--position-similarity`` or
above with no tie (``ocr_positions.locate_fuzzy``), labelled "position from <label>";
otherwise "no position". Answers autosave in the browser (localStorage, when available), can
be imported from a saved file, and download as ``r3-a0-text-confirm-v1`` JSON bound to the v2
and review hashes. No network, no external script. ``boxes.json`` records every match and
the re-run drift (reported, never applied to the candidate list).

``apply``: ``ocr_v3.build_v3`` on a downloaded answer file and its decision-368
interpretation -> ground truth v3, its with-flagged view and a change report.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import load_json, require_inside, sha256_file
from ocr_boxes import (
    boxes_for_ground_truth,
    crop_image,
    crop_window,
    drift,
    locate,
    read_boxed,
    scale_box,
)
from ocr_positions import locate_fuzzy
from ocr_review import CONFIRM_SCHEMA, MODES, candidate_id
from ocr_v3 import build_v3, with_flagged
from score_ocr import read_outputs

# Button labels are Vietnamese for the user (PM request); exported values stay English.
CHOICES = (("present", "có trong ảnh"), ("absent", "không có"), ("unsure", "không chắc"))
# Display notes for the stored readers that have no box output (review.json reader names).
NO_BOX_NOTES = {
    "qwen35_2b_vlm": "no position (VLM)",
    "paddleocr_vl": "no position (PaddleOCR-VL OCR mode returns text only)",
}


class CropSettings:
    def __init__(self, padding: float, min_height: int, max_scale: float) -> None:
        self.padding, self.min_height, self.max_scale = padding, min_height, max_scale


def _line_status(line: Mapping[str, object]) -> str:
    modes = ", ".join(f"{mode} {line[mode]}" for mode in MODES)
    return modes + ("; low legibility" if line.get("low_legibility") else "")


def _reader_texts(row: Mapping[str, object]) -> str:
    return "; ".join(
        f"{html.escape(str(name))}: <code>{html.escape(str(text))}</code>"
        for name, text in row["readers"].items()  # type: ignore[union-attr]
    )


def _original_boxes(
    located: Mapping[str, object], size: Sequence[int]
) -> tuple[list[list[float]], list[str]]:
    """Boxes of every reader that found the row, in original-image pixels, and the notes for
    readers that could not place it."""

    boxes: list[list[float]] = []
    notes: list[str] = []
    for reader, entry in located["readers"].items():  # type: ignore[union-attr]
        fuzzy = entry.get("fuzzy")
        if entry["status"] in ("found", "matched"):
            boxes += [scale_box(box, entry["input_size"], size) for box in entry["boxes"]]
        if entry["status"] == "matched":
            notes.append(
                f"position from {entry['label']} ({reader} read {fuzzy['line_text']!r} there, "
                f"similarity {fuzzy['score']})"
            )
        elif entry["status"] == "not_reproduced":
            notes.append(f"no position ({reader} re-run no longer returns this text)")
        elif entry["status"] == "no_boxes":
            note = NO_BOX_NOTES.get(reader, f"no position ({reader} has no boxes)")
            if fuzzy:
                best = f", best {fuzzy['line_text']!r}" if "line_text" in fuzzy else ""
                note += f"; position run: {fuzzy['status']} (similarity {fuzzy['score']}{best})"
            notes.append(note)
    return boxes, notes


def _crops(
    page_dir: Path, image_file: Path, boxes: list[list[float]], stem: str, crop: CropSettings
) -> list[str]:
    from PIL import Image

    links = []
    with Image.open(image_file) as opened:
        rgb = opened.convert("RGB")
    for index, box in enumerate(boxes, 1):
        window, scale = crop_window(box, rgb.size, crop.padding, crop.min_height, crop.max_scale)
        name = f"crops/{stem}-{index}.png"
        crop_image(rgb, window, scale).save(page_dir / name)
        links.append(name)
    return links


def _rect(box: list[float], css: str, title: str) -> str:
    x, y, w, h = box[0], box[1], box[2] - box[0], box[3] - box[1]
    return (
        f'<rect class="{css}" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
        f'vector-effect="non-scaling-stroke"><title>{html.escape(title)}</title></rect>'
    )


def _figure(link: str, size: Sequence[int], shapes: list[str], image_id: str) -> str:
    width, height = size
    href = html.escape(link)
    return (
        f'<a href="{href}" target="_blank" title="open full size">'
        f'<svg class="shot" viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="{html.escape(image_id)}"><image href="{href}" width="{width}" '
        f'height="{height}"/>{"".join(shapes)}</svg></a>'
        '<p class="legend"><span class="k cand">numbered</span> candidates, '
        '<span class="k v2">green</span> text already in the ground truth (found by a reader), '
        '<span class="k mis">dashed</span> likely misreads</p>'
    )


def _candidate_row(
    number: int, row: Mapping[str, object], crops: list[str], notes: list[str]
) -> str:
    buttons = " ".join(
        f'<label class="choice"><input type="radio" name="c{number}" value="{value}"> '
        f"{text}</label>"
        for value, text in CHOICES
    )
    images = "".join(
        f'<img class="crop" src="{html.escape(link)}" alt="#{number}">' for link in crops
    )
    note = "".join(f"<small class='note'>{html.escape(text)}</small>" for text in notes)
    return (
        f'<div class="candidate" data-candidate="{html.escape(candidate_id(row))}" '
        f'data-number="{number}"><div><b>#{number}</b> {_reader_texts(row)}</div>'
        f'<div class="pick"><div>{images}{note}</div><div>{buttons}<br>'
        '<input type="text" size="40" '
        'placeholder="corrected text (optional; type \\n between lines)"></div></div></div>'
    )


def build_cards(
    v2: Mapping[str, object],
    review: Mapping[str, object],
    assets: Mapping[str, tuple[str, tuple[int, int]]],
    located: Mapping[str, Sequence[Mapping[str, object]]],
    boxed: Mapping[str, Mapping[str, Mapping[str, object]]],
    page_dir: Path,
    crop: CropSettings,
) -> tuple[list[str], int]:
    """HTML cards (images with candidates first) and the number of candidates on them."""

    images = v2["images"]  # type: ignore[assignment]
    known = {image["image_id"] for image in images}  # type: ignore[union-attr]
    candidates = list(review["missing_candidates"])  # type: ignore[call-overload]
    misreads = list(review["likely_misreads"])  # type: ignore[call-overload]
    unknown = sorted({str(row["image_id"]) for row in candidates + misreads} - known)
    if unknown:
        raise ValueError(f"review rows name images the ground truth does not have: {unknown}")
    pairs = {
        "candidates": list(zip(candidates, located["candidates"], strict=True)),
        "misreads": list(zip(misreads, located["misreads"], strict=True)),
    }
    cards: list[tuple[bool, str]] = []
    number = 0
    for image in images:  # type: ignore[union-attr]
        image_id = image["image_id"]
        link, size = assets[image_id]
        shapes: list[str] = []
        lines = []
        for line in image["lines"]:
            if line["lenient"] == "placeholder":
                boxes = []
            else:
                boxes = [
                    scale_box(box, record[image_id]["input_size"], size)
                    for record in boxed.values()
                    if image_id in record and record[image_id]["lines"] is not None
                    for box in boxes_for_ground_truth(record[image_id]["lines"], line["text"])
                ]
            shapes += [_rect(box, "v2", f"in ground truth: {line['text']}") for box in boxes]
            lines.append(
                f"<li><code>{html.escape(str(line['text']))}</code> "
                f"<small>{html.escape(_line_status(line))}</small></li>"
            )
        near = []
        for index, (row, place) in enumerate(pairs["misreads"]):
            if row["image_id"] != image_id:
                continue
            boxes, notes = _original_boxes(place, size)
            title = "likely misread: " + "; ".join(map(str, row["readers"].values()))
            shapes += [_rect(box, "mis", title) for box in boxes]
            crops = _crops(page_dir, page_dir / link, boxes, f"m{index + 1}", crop)
            pictures = "".join(f'<img class="crop small" src="{c}" alt="">' for c in crops)
            near.append(
                f"<li>{_reader_texts(row)} <small>(similar to "
                f"<code>{html.escape(str(row['nearest_ground_truth']))}</code>, "
                f"{row['similarity']})</small> {pictures}"
                f"{''.join(f'<small class=note>{html.escape(n)}</small>' for n in notes)}</li>"
            )
        rows = []
        for row, place in pairs["candidates"]:
            if row["image_id"] != image_id:
                continue
            number += 1
            boxes, notes = _original_boxes(place, size)
            for box in boxes:
                shapes.append(
                    f'<g class="cand c{number}">{_rect(box, "cand", f"#{number}")}'
                    f'<text class="num" x="{box[0]:.1f}" y="{max(box[1] - 3, 12):.1f}" '
                    f'font-size="{max(size) / 45:.0f}">{number}</text></g>'
                )
            crops = _crops(page_dir, page_dir / link, boxes, f"c{number}", crop)
            rows.append(_candidate_row(number, row, crops, notes))
        misread_part = (
            f"<details><summary>{len(near)} likely misreads of listed lines (no answer "
            f"needed)</summary><ul>{''.join(near)}</ul></details>"
            if near
            else ""
        )
        candidate_part = (
            f"<h4>Text a reader found that the ground truth lacks ({len(rows)})</h4>{''.join(rows)}"
            if rows
            else "<p><i>No reader candidates for this image.</i></p>"
        )
        name = html.escape(image_id)
        cards.append(
            (
                bool(rows),
                f'<section><h3>{name}</h3><div class="card"><div class="shotcol">'
                f'{_figure(link, size, shapes, image_id)}</div><div class="list">'
                f"<h4>Current ground truth v2 (read-only)</h4><ul>{''.join(lines)}</ul>"
                f"{misread_part}{candidate_part}"
                "<h4>Missing text (chữ còn thiếu)</h4>"
                f'<textarea data-image="{name}" rows="2" cols="50" placeholder="text in the '
                'image that no line above lists; one line per row (optional)"></textarea>'
                "</div></div></section>",
            )
        )
    ordered = [card for has, card in cards if has] + [card for has, card in cards if not has]
    return ordered, number


SCRIPT = """
const KEY = "r3-a0-text-confirm:" + GT + ":" + REVIEW;
function collect() {
  const out = {schema: SCHEMA, ground_truth_sha256: GT, review_sha256: REVIEW,
               saved_at: new Date().toISOString(), candidates: {}, missing_text: {}};
  for (const card of document.querySelectorAll("[data-candidate]")) {
    const checked = card.querySelector("input[type=radio]:checked");
    const text = card.querySelector("input[type=text]").value.trim();
    if (checked || text) {
      out.candidates[card.dataset.candidate] = {answer: checked ? checked.value : null, text: text};
    }
  }
  for (const box of document.querySelectorAll("textarea[data-image]")) {
    if (box.value.trim()) out.missing_text[box.dataset.image] = box.value.trim();
  }
  return out;
}
function showCount() {
  const total = document.querySelectorAll("[data-candidate]").length;
  const done = document.querySelectorAll("[data-candidate] input[type=radio]:checked").length;
  document.getElementById("count").textContent = done + " / " + total + " candidates answered";
}
function autosave() {
  showCount();
  try {
    localStorage.setItem(KEY, JSON.stringify(collect()));
    document.getElementById("autosave").textContent = "autosaved in this browser";
  } catch (e) {
    document.getElementById("autosave").textContent = "autosave off: use the download button";
  }
}
function applyAnswers(saved) {
  for (const card of document.querySelectorAll("[data-candidate]")) {
    const entry = (saved.candidates || {})[card.dataset.candidate];
    if (!entry) continue;
    for (const radio of card.querySelectorAll("input[type=radio]")) {
      radio.checked = radio.value === entry.answer;
    }
    card.querySelector("input[type=text]").value = entry.text || "";
  }
  for (const box of document.querySelectorAll("textarea[data-image]")) {
    box.value = (saved.missing_text || {})[box.dataset.image] || "";
  }
}
function restore() {
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem(KEY) || "null"); } catch (e) { saved = null; }
  if (saved && typeof saved === "object") applyAnswers(saved);
}
function importAnswers(file) {
  const reader = new FileReader();
  reader.onload = function () {
    let saved = null;
    try { saved = JSON.parse(reader.result); } catch (e) { saved = null; }
    if (!saved || saved.schema !== SCHEMA || saved.ground_truth_sha256 !== GT ||
        saved.review_sha256 !== REVIEW) {
      document.getElementById("autosave").textContent =
        "import refused: the file was not saved from this candidate list";
      return;
    }
    applyAnswers(saved);
    autosave();
  };
  reader.readAsText(file);
}
function highlight(event) {
  const card = event.target.closest ? event.target.closest("[data-number]") : null;
  if (!card) return;
  for (const el of document.querySelectorAll(".hl")) el.classList.remove("hl");
  card.classList.add("hl");
  for (const el of document.querySelectorAll(".c" + card.dataset.number)) el.classList.add("hl");
}
function download() {
  const blob = new Blob([JSON.stringify(collect(), null, 1)], {type: "application/json"});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "r3-a0-text-confirm.json";
  a.click();
}
document.addEventListener("input", autosave);
document.addEventListener("change", autosave);
document.addEventListener("click", highlight);
document.getElementById("import").addEventListener("change", function (event) {
  if (event.target.files && event.target.files[0]) importAnswers(event.target.files[0]);
});
restore();
showCount();
"""

STYLE = (
    "body{font-family:sans-serif;max-width:1500px;margin:auto;padding:0 8px}"
    "section{border-top:1px solid #999;padding:8px 0}.card{display:flex;gap:16px}"
    ".shotcol{flex:0 0 46%;position:sticky;top:48px;align-self:flex-start}.list{flex:1}"
    ".shot{width:100%;height:auto;max-height:78vh}.legend{font-size:.85em;margin:2px 0}"
    "rect{fill:none;stroke-width:2}rect.cand{stroke:#e60}rect.v2{stroke:#1a1}"
    "rect.mis{stroke:#777;stroke-dasharray:6 4}.hl rect.cand{stroke:#d0d;stroke-width:5}"
    "text.num{fill:#e60;font-weight:bold;paint-order:stroke;stroke:#fff;stroke-width:3px}"
    ".hl text.num{fill:#d0d}.k{font-weight:bold}.k.cand{color:#e60}.k.v2{color:#1a1}"
    ".k.mis{color:#777}.candidate{border-left:4px solid #e60;margin:8px 0;padding:4px 8px;"
    "cursor:pointer}.candidate.hl{background:#fbe7fb;border-left-color:#d0d}"
    ".pick{display:flex;gap:12px;align-items:center;flex-wrap:wrap}"
    "img.crop{max-width:420px;max-height:150px;border:1px solid #e60;display:block;margin:2px 0}"
    "img.crop.small{display:inline-block;max-height:60px;border-color:#777}"
    ".note{display:block;color:#a00}label.choice{display:inline-block;border:1px solid #888;"
    "border-radius:4px;padding:2px 8px;margin:3px 4px 3px 0;cursor:pointer}"
    "label.choice:has(input:checked){background:#cde}#bar{position:sticky;top:0;z-index:2;"
    "background:#fff;padding:4px 0;border-bottom:1px solid #ccc}button{font-size:1.1em}"
)


def build_page(cards: list[str], candidates: int, gt_sha: str, review_sha: str) -> str:
    constants = (
        f"const SCHEMA={json.dumps(CONFIRM_SCHEMA)};const GT={json.dumps(gt_sha)};"
        f"const REVIEW={json.dumps(review_sha)};"
    )
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f"<title>R3-PHASE-A0 text check</title><style>{STYLE}</style></head><body>"
        "<h1>R3-PHASE-A0: check the text in the images</h1>"
        f"<p>The text readers found {candidates} lines that the ground truth does not list. "
        "Each one has a number, a box with the same number on the image and an enlarged crop. "
        "Click a candidate to highlight its box. Say whether that text is really in the image; "
        "if it is but the reading is wrong, type the right text. You can also type any text "
        "that is still missing. Green boxes are text already counted; dashed boxes are likely "
        "misreads, only for reference. Answers are kept in this browser; press the button to "
        "download the JSON file and hand it to the PM. Answers saved from the earlier page can "
        "be imported.</p>"
        '<div id="bar"><button onclick="download()">Download answers (JSON)</button> '
        '<label>Import answers (JSON) <input type="file" id="import" '
        'accept=".json,application/json"></label> '
        '<span id="count"></span> <small id="autosave"></small></div>'
        f"{''.join(cards)}"
        f"<script>{constants}{SCRIPT}</script>"
        "</body></html>"
    )


def copy_images(
    v2: Mapping[str, object], root: Path, page_dir: Path
) -> dict[str, tuple[str, tuple[int, int]]]:
    """Copy each ground-truth image into ``page_dir/images`` after checking its sha256;
    return its relative link and pixel size."""

    from PIL import Image

    image_root = require_inside(root, root / str(v2["image_root"]))
    (page_dir / "images").mkdir()
    assets: dict[str, tuple[str, tuple[int, int]]] = {}
    for image in v2["images"]:  # type: ignore[union-attr]
        source = require_inside(root, image_root / image["path"])
        data = source.read_bytes()
        if hashlib.sha256(data).hexdigest() != image["sha256"]:
            raise ValueError(f"{image['image_id']}: image bytes do not match the ground truth")
        name = f"images/{image['image_id']}{source.suffix.lower()}"
        (page_dir / name).write_bytes(data)
        with Image.open(page_dir / name) as opened:
            assets[image["image_id"]] = (name, opened.size)
    return assets


def _frozen(path: Path, expected: str) -> None:
    if sha256_file(path) != expected:
        raise SystemExit(f"{path.name} does not match its frozen sha256")


def _write_json(path: Path, document: object) -> None:
    path.write_text(
        json.dumps(document, indent=1, ensure_ascii=False) + "\n", "utf-8", newline="\n"
    )
    print(path.name, sha256_file(path))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    page = commands.add_parser("page", help="build the confirmation page")
    apply = commands.add_parser("apply", help="apply a downloaded answer file -> ground truth v3")
    for sub in (page, apply):
        sub.add_argument("--project-root", type=Path, required=True)
        sub.add_argument("--ground-truth", type=Path, required=True, help="ground truth v2")
        sub.add_argument("--ground-truth-sha256", required=True)
        sub.add_argument("--review", type=Path, required=True, help="ocr_review.py review.json")
        sub.add_argument("--review-sha256", required=True)
        sub.add_argument("--out-dir", type=Path, required=True)
    page.add_argument(
        "--boxed-reader",
        nargs=2,
        action="append",
        metavar=("NAME", "JSONL"),
        required=True,
        help="a reader re-run that kept per-line boxes (ocr_readers.py lines)",
    )
    page.add_argument(
        "--stored-reader",
        nargs=2,
        action="append",
        metavar=("NAME", "JSONL"),
        required=True,
        help="the stored run each boxed reader is compared with for drift",
    )
    page.add_argument(
        "--position-reader",
        nargs=3,
        action="append",
        metavar=("NAME", "LABEL", "JSONL"),
        required=True,
        help="a boxed run of another setting (Spotting, VLM grounding) that places NAME's "
        "rows without boxes by text similarity, shown as 'position from LABEL'",
    )
    page.add_argument(
        "--position-similarity", type=float, required=True, help="match floor, (0, 1]"
    )
    page.add_argument("--crop-padding", type=float, required=True, help="x box height, >= 0")
    page.add_argument("--crop-min-height", type=int, required=True, help="upscale target px")
    page.add_argument("--crop-max-scale", type=float, required=True, help="upscale cap, >= 1")
    page.add_argument("--misread-similarity", type=float, required=True, help="drift split")
    apply.add_argument("--confirmation", type=Path, required=True)
    apply.add_argument("--confirmation-sha256", required=True)
    apply.add_argument(
        "--interpretation", type=Path, required=True, help="decision-368/372 field interpretation"
    )
    apply.add_argument(
        "--boxed-reader",
        nargs=2,
        action="append",
        metavar=("NAME", "JSONL"),
        required=True,
        help="reader runs with per-line boxes (candidate and v2 line positions)",
    )
    args = parser.parse_args(argv)
    if args.command == "page":
        if args.crop_padding < 0 or args.crop_min_height < 1 or args.crop_max_scale < 1:
            parser.error("need crop padding >= 0, min height >= 1 and max scale >= 1")
        if not 0 < args.misread_similarity <= 1 or not 0 < args.position_similarity <= 1:
            parser.error("--misread-similarity and --position-similarity must be in (0, 1]")
        if {name for name, _ in args.boxed_reader} != {name for name, _ in args.stored_reader}:
            parser.error("every boxed reader needs exactly its stored run, and no other")
        position_names = [name for name, _, _ in args.position_reader]
        if len(set(position_names)) != len(position_names):
            parser.error("one --position-reader per reader name")
    root = args.project_root.resolve(strict=True)
    gt_path = require_inside(root, args.ground_truth)
    review_path = require_inside(root, args.review)
    _frozen(gt_path, args.ground_truth_sha256)
    _frozen(review_path, args.review_sha256)
    v2, review = load_json(gt_path), load_json(review_path)
    out = require_inside(root, args.out_dir)
    if args.command == "page":
        boxed = {
            name: read_boxed(require_inside(root, Path(raw))) for name, raw in args.boxed_reader
        }
        stored = {
            name: read_outputs(require_inside(root, Path(raw))) for name, raw in args.stored_reader
        }
        positions = {
            name: (label, read_boxed(require_inside(root, Path(raw))))
            for name, label, raw in args.position_reader
        }
        crop = CropSettings(args.crop_padding, args.crop_min_height, args.crop_max_scale)
        located = {
            key: locate_fuzzy(
                locate(review[field], boxed),  # type: ignore[index]
                positions,
                args.position_similarity,
            )
            for key, field in (
                ("candidates", "missing_candidates"),
                ("misreads", "likely_misreads"),
            )
        }
        listed = {
            candidate_id(row)
            for row in review["missing_candidates"] + review["likely_misreads"]  # type: ignore[index]
        }
        drifts = [
            drift(
                v2,  # type: ignore[arg-type]
                name,
                stored[name][0],
                boxed[name],
                args.misread_similarity,
                listed,
                unverifiable=stored[name][1]["unverifiable_images"],
            )
            for name in sorted(boxed)
        ]
        out.mkdir(parents=True, exist_ok=False)
        (out / "crops").mkdir()
        assets = copy_images(v2, root, out)  # type: ignore[arg-type]
        cards, candidates = build_cards(v2, review, assets, located, boxed, out, crop)  # type: ignore[arg-type]
        page_path = out / "index.html"
        page_path.write_text(
            build_page(cards, candidates, args.ground_truth_sha256, args.review_sha256),
            "utf-8",
            newline="\n",
        )
        _write_json(
            out / "boxes.json",
            {
                "ground_truth_sha256": args.ground_truth_sha256,
                "review_sha256": args.review_sha256,
                "boxed_readers": {n: sha256_file(Path(p)) for n, p in args.boxed_reader},
                "stored_readers": {n: sha256_file(Path(p)) for n, p in args.stored_reader},
                "position_readers": {
                    n: {"label": label, "sha256": sha256_file(Path(p))}
                    for n, label, p in args.position_reader
                },
                "position_similarity": args.position_similarity,
                "crop": vars(crop),
                **located,
                "drift": drifts,
            },
        )
        print(page_path, "cards", len(cards), "candidates", candidates)
        return 0
    confirmation_path = require_inside(root, args.confirmation)
    _frozen(confirmation_path, args.confirmation_sha256)
    boxed_paths = {name: require_inside(root, Path(raw)) for name, raw in args.boxed_reader}
    boxed = {name: read_boxed(path) for name, path in boxed_paths.items()}
    boxed_runs = {
        name: {"path": path.relative_to(root).as_posix(), "sha256": sha256_file(path)}
        for name, path in boxed_paths.items()
    }
    interpretation_path = require_inside(root, args.interpretation)
    candidates = list(review["missing_candidates"])  # type: ignore[index]
    v3, report = build_v3(
        v2,  # type: ignore[arg-type]
        load_json(confirmation_path),  # type: ignore[arg-type]
        load_json(interpretation_path),  # type: ignore[arg-type]
        candidates,
        locate(candidates, boxed),
        boxed,
        v2_sha256=args.ground_truth_sha256,
        review_sha256=args.review_sha256,
        confirmation_sha256=args.confirmation_sha256,
        interpretation_sha256=sha256_file(interpretation_path),
        boxed_runs=boxed_runs,
    )
    out.mkdir(parents=True, exist_ok=False)
    _write_json(out / "ocr-ground-truth-v3.json", v3)
    _write_json(out / "ocr-ground-truth-v3-with-flagged.json", with_flagged(v3))
    _write_json(out / "text-confirm-report.json", report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

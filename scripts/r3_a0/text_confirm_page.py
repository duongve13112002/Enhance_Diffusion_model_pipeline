"""R3-PHASE-A0 item b: a static page where the user confirms the missing-text candidates.

``page``: one card per ground-truth text image (images with candidates first): the image
(copied into the page folder after its sha256 is checked), its v2 lines read-only, each
candidate from ``review.json`` with present / absent / unsure and an optional corrected text,
and one free missing-text field. Likely misreads sit collapsed under the line they resemble
and need no answer. Answers autosave in the browser (localStorage, when available) and a
button downloads them as ``r3-a0-text-confirm-v1`` JSON bound to the v2 and review hashes.
No network, no external script.

``apply``: ``ocr_review.build_v3`` on a downloaded answer file -> ground truth v3, its
with-low-legibility view and a change report.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import sys
from collections.abc import Mapping
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import load_json, normalize_lenient, require_inside, sha256_file
from ocr_review import (
    CONFIRM_SCHEMA,
    MODES,
    build_v3,
    candidate_id,
    with_low_legibility,
)

# Button labels are Vietnamese for the user (PM request); exported values stay English.
CHOICES = (("present", "có trong ảnh"), ("absent", "không có"), ("unsure", "không chắc"))


def _line_status(line: Mapping[str, object]) -> str:
    modes = ", ".join(f"{mode} {line[mode]}" for mode in MODES)
    return modes + ("; low legibility" if line.get("low_legibility") else "")


def _reader_texts(row: Mapping[str, object]) -> str:
    readers = row["readers"]  # type: ignore[assignment]
    return "; ".join(
        f"{html.escape(str(name))}: <code>{html.escape(str(text))}</code>"
        for name, text in readers.items()  # type: ignore[union-attr]
    )


def _misread_block(rows: list[Mapping[str, object]], summary: str) -> str:
    if not rows:
        return ""
    items = "".join(
        f"<li>{_reader_texts(row)} <small>(similarity {row['similarity']})</small></li>"
        for row in rows
    )
    head = f"<summary>{len(rows)} {summary} (no answer needed)</summary>"
    return f"<details>{head}<ul>{items}</ul></details>"


def _candidate_row(number: int, row: Mapping[str, object]) -> str:
    name = f"c{number}"
    buttons = " ".join(
        f'<label class="choice"><input type="radio" name="{name}" value="{value}"> {text}</label>'
        for value, text in CHOICES
    )
    return (
        f'<div class="candidate" data-candidate="{html.escape(candidate_id(row))}">'
        f"<div>{_reader_texts(row)}</div><div>{buttons}</div>"
        '<input type="text" size="50" '
        'placeholder="corrected text (optional; type \\n between lines)"></div>'
    )


def build_cards(
    v2: Mapping[str, object],
    review: Mapping[str, object],
    image_links: Mapping[str, str],
) -> tuple[list[str], int]:
    """HTML cards (images with candidates first) and the number of candidates on them."""

    images = v2["images"]  # type: ignore[assignment]
    known = {image["image_id"] for image in images}  # type: ignore[union-attr]
    candidates = list(review["missing_candidates"])  # type: ignore[call-overload]
    misreads = list(review["likely_misreads"])  # type: ignore[call-overload]
    unknown = sorted({str(row["image_id"]) for row in candidates + misreads} - known)
    if unknown:
        raise ValueError(f"review rows name images the ground truth does not have: {unknown}")
    cards: list[tuple[bool, str]] = []
    number = 0
    for image in images:  # type: ignore[union-attr]
        image_id = image["image_id"]
        own = [row for row in candidates if row["image_id"] == image_id]
        near = [row for row in misreads if row["image_id"] == image_id]
        placed: set[int] = set()
        lines = []
        for line in image["lines"]:
            form = normalize_lenient(str(line["text"]))
            under = [
                row for row in near if row["nearest_ground_truth"] == form and id(row) not in placed
            ]
            placed.update(id(row) for row in under)
            lines.append(
                f"<li><code>{html.escape(str(line['text']))}</code> "
                f"<small>{html.escape(_line_status(line))}</small>"
                f"{_misread_block(under, 'likely misreads of this line')}</li>"
            )
        rest = [row for row in near if id(row) not in placed]
        rows = []
        for row in own:
            number += 1
            rows.append(_candidate_row(number, row))
        name, href = html.escape(image_id), html.escape(image_links[image_id])
        candidate_part = (
            f"<h4>Text a reader found that the ground truth lacks ({len(own)})</h4>{''.join(rows)}"
            if own
            else "<p><i>No reader candidates for this image.</i></p>"
        )
        cards.append(
            (
                bool(own),
                f'<section><h3>{name}</h3><a href="{href}" target="_blank">'
                f'<img src="{href}" alt="{name}"></a>'
                f"<h4>Current ground truth v2 (read-only)</h4><ul>{''.join(lines)}</ul>"
                f"{_misread_block(rest, 'likely misreads of no listed line')}"
                f"{candidate_part}"
                "<h4>Missing text (chữ còn thiếu)</h4>"
                f'<textarea data-image="{name}" rows="2" cols="60" placeholder="text in the '
                'image that no line above lists; one line per row (optional)"></textarea>'
                "</section>",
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
function restore() {
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem(KEY) || "null"); } catch (e) { saved = null; }
  if (!saved || typeof saved !== "object") return;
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
function download() {
  const blob = new Blob([JSON.stringify(collect(), null, 1)], {type: "application/json"});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "r3-a0-text-confirm.json";
  a.click();
}
document.addEventListener("input", autosave);
document.addEventListener("change", autosave);
restore();
showCount();
"""

STYLE = (
    "body{font-family:sans-serif;max-width:1100px;margin:auto}img{max-width:560px;max-height:560px}"
    "section{border-top:1px solid #999;padding:8px 0}.candidate{border-left:3px solid #69c;"
    "margin:6px 0;padding:4px 8px}label.choice{display:inline-block;border:1px solid #888;"
    "border-radius:4px;padding:2px 8px;margin:3px 4px 3px 0;cursor:pointer}"
    "label.choice:has(input:checked){background:#cde}#bar{position:sticky;top:0;background:#fff;"
    "padding:4px 0;border-bottom:1px solid #ccc}button{font-size:1.1em}"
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
        "For each one, say whether that text is really in the image; if it is but the reading "
        "is wrong, type the right text. In each image you can also type any text that is still "
        "missing. The likely misreads under the existing lines are only for reference. "
        "Answers are kept in this browser; press the button to download the JSON file and hand "
        "it to the PM.</p>"
        '<div id="bar"><button onclick="download()">Download answers (JSON)</button> '
        '<span id="count"></span> <small id="autosave"></small></div>'
        f"{''.join(cards)}"
        f"<script>{constants}{SCRIPT}</script>"
        "</body></html>"
    )


def copy_images(v2: Mapping[str, object], root: Path, page_dir: Path) -> dict[str, str]:
    """Copy each ground-truth image into ``page_dir/images`` after checking its sha256."""

    image_root = require_inside(root, root / str(v2["image_root"]))
    (page_dir / "images").mkdir()
    links: dict[str, str] = {}
    for image in v2["images"]:  # type: ignore[union-attr]
        source = require_inside(root, image_root / image["path"])
        data = source.read_bytes()
        if hashlib.sha256(data).hexdigest() != image["sha256"]:
            raise ValueError(f"{image['image_id']}: image bytes do not match the ground truth")
        name = f"images/{image['image_id']}{source.suffix.lower()}"
        (page_dir / name).write_bytes(data)
        links[image["image_id"]] = name
    return links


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
    apply.add_argument("--confirmation", type=Path, required=True)
    args = parser.parse_args(argv)
    root = args.project_root.resolve(strict=True)
    gt_path = require_inside(root, args.ground_truth)
    review_path = require_inside(root, args.review)
    _frozen(gt_path, args.ground_truth_sha256)
    _frozen(review_path, args.review_sha256)
    v2, review = load_json(gt_path), load_json(review_path)
    out = require_inside(root, args.out_dir)
    if args.command == "page":
        out.mkdir(parents=True, exist_ok=False)
        links = copy_images(v2, root, out)  # type: ignore[arg-type]
        cards, candidates = build_cards(v2, review, links)  # type: ignore[arg-type]
        page_path = out / "index.html"
        page_path.write_text(
            build_page(cards, candidates, args.ground_truth_sha256, args.review_sha256),
            "utf-8",
            newline="\n",
        )
        print(page_path, "cards", len(cards), "candidates", candidates)
        return 0
    v3, report = build_v3(
        v2,  # type: ignore[arg-type]
        load_json(require_inside(root, args.confirmation)),  # type: ignore[arg-type]
        list(review["missing_candidates"]),  # type: ignore[index]
        args.ground_truth_sha256,
        args.review_sha256,
    )
    out.mkdir(parents=True, exist_ok=False)
    _write_json(out / "ocr-ground-truth-v3.json", v3)
    _write_json(out / "ocr-ground-truth-v3-with-low-legibility.json", with_low_legibility(v3))
    _write_json(out / "text-confirm-report.json", report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

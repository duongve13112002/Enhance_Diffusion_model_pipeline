"""R3-PHASE-A0 item b: apply the user's text labels to the ground truth, and list reader lines
the ground truth lacks (for the user to confirm; never added automatically).

v2 rules (v1 ``line_fields``: uncertain lines wait for the user's label):

- ``correct``: the agent's text stands; every mode that was ``uncertain`` becomes ``certain``.
  A bracketed placeholder (``[Han-Nom calligraphy ...]``) is not text a reader can return, so
  a confirmed placeholder is recorded as ``placeholder`` in both modes and never scored.
- ``wrong`` + text: the user's text replaces the line verbatim, both modes ``certain``; a
  literal ``\\n`` in the user's text is a line break (each part stripped). Line recall is a
  substring test over the whole reader output, so a part whose form in a mode equals another
  line of the same image would only double-count: that mode becomes ``duplicate`` (unscored),
  and a part duplicate in both modes is not added at all (recorded as merged).
- ``illegible``, and every line named by ``--low-legibility`` (decision 367): flagged
  ``low_legibility``; v2 leaves it unscored (its scored modes read ``low_legibility``) and
  ``with_low_legibility`` gives the view that scores it in both modes (for an ``illegible``
  line that is the agent's own unconfirmed reading).
- an uncertain line without a label stays ``uncertain``.

v3 (``build_v3``): the user's answers from the text-confirmation page applied to v2; the CLI
is ``text_confirm_page.py apply``.
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from collections.abc import Collection, Mapping
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (
    levenshtein,
    load_json,
    normalize_lenient,
    normalize_strict,
    require_inside,
    sha256_file,
)
from score_ocr import read_outputs

MODES = ("lenient", "strict")
LOW = "low_legibility"
USER_LINE_BREAK = "\\n"  # the label page's text box cannot hold a newline; the user types \n
_PLACEHOLDER = re.compile(r"^\[.*\]$")
_READER_LINE_BREAK = re.compile(r"\n|<br\s*/?>", re.IGNORECASE)
_READER_MARKUP = re.compile(r"</?[a-zA-Z][^<>]*>")  # Surya's inline <b>, <i>, <sup> tags
# protocol-bound: the no-text answer fixed by vlm_judge_reader.READER_PROMPT; a reader line that
# is exactly this word is that answer, not text (a real sign reading only "NONE" would be lost).
NO_TEXT_ANSWER = "NONE"
# protocol-bound: the export of the text-confirmation page (text_confirm_page.py)
CONFIRM_SCHEMA = "r3-a0-text-confirm-v1"
CONFIRM_ANSWERS = ("present", "absent", "unsure")


def build_v2(
    ground_truth: Mapping[str, object],
    labels: Mapping[str, str],
    v1_sha256: str,
    low_legibility: Collection[str],
) -> tuple[dict[str, object], list[dict[str, object]]]:
    """Return the v2 ground truth and one change record per applied label."""

    v2 = copy.deepcopy(dict(ground_truth))
    changes: list[dict[str, object]] = []
    known: set[str] = set()
    for image in v2["images"]:  # type: ignore[union-attr]
        slots: list[list[dict[str, object]]] = []
        records: dict[int, dict[str, object]] = {}  # slot index -> change record
        pending: list[tuple[int, str, dict[str, object]]] = []
        for index, line in enumerate(image["lines"]):
            key = f"b|{image['image_id']}|{index}"
            label = labels.get(key)
            known.add(key)
            uncertain = [mode for mode in MODES if line[mode] == "uncertain"]
            if label is None:
                if key in low_legibility:
                    raise ValueError(f"{key}: low legibility needs a user label")
                slots.append([line])
                continue
            if not uncertain:
                raise ValueError(f"{key}: labelled, but the line was not uncertain")
            record: dict[str, object] = {"key": key, "label": label, "v1_text": line["text"]}
            changes.append(record)
            records[len(slots)] = record
            if label == "correct":
                if _PLACEHOLDER.match(line["text"]):
                    line = {**line, "lenient": "placeholder", "strict": "placeholder"}
                else:
                    line = {**line, **dict.fromkeys(uncertain, "certain")}
                slots.append([{**line, "user_label": label}])
            elif label == "illegible":
                # Readable only in the with-low-legibility view (flagged below).
                slots.append(
                    [{**line, "lenient": "certain", "strict": "certain", "user_label": label}]
                )
            elif label == "wrong":
                text = labels.get(f"{key}|text") or ""
                if not _user_parts(text):
                    raise ValueError(f"{key}: wrong without the right text")
                record["user_text"] = text
                pending.append((len(slots), text, record))
                slots.append([])  # filled below, once every kept line is known
            else:
                raise ValueError(f"{key}: unknown label {label!r}")
            if label == "illegible" or key in low_legibility:
                record[LOW] = True
        # Duplicates are judged per mode against every kept line and every earlier correction.
        seen = {
            mode: {_form(str(line["text"]), mode) for slot in slots for line in slot}
            for mode in MODES
        }
        for slot, text, record in pending:
            note = f"user correction of v1 line {record['v1_text']!r}"
            added, merged = _add_parts(
                _user_parts(text), seen, _ALL_CERTAIN, user_label="wrong", note=note
            )
            slots[slot] = added
            record["merged_duplicates"] = merged
        image["lines"] = []
        for index, slot_lines in enumerate(slots):
            record = records.get(index)
            for line in slot_lines:
                if record is not None and record.get(LOW):
                    line[LOW] = True
                    for mode in MODES:
                        if line[mode] == "certain":
                            line[mode] = LOW
                image["lines"].append(line)
            if record is not None:
                record["v2_lines"] = [
                    {key: line[key] for key in ("text", *MODES)} for line in slot_lines
                ]
    stray = sorted(
        {key for key in labels if key.startswith("b|") and _base(key) not in known}
        | {key for key in low_legibility if key not in known}
    )
    if stray:
        raise ValueError(f"labels name lines the ground truth does not have: {stray}")
    v2["schema"] = "r3-a0-ocr-ground-truth-v2"
    v2["origin"] = (
        f"v1 (sha256 {v1_sha256}) with the user's label-page answers applied by "
        "scripts/r3_a0/ocr_review.py; user corrections are verbatim; low-legibility lines "
        f"(decision 367): {sorted({*low_legibility, *_illegible(labels)})}"
    )
    v2["line_fields"] = (
        "text; lenient and strict are certain (scored), uncertain (unlabelled), placeholder "
        "(confirmed untranscribed script), duplicate (a user correction repeating another line "
        "in that mode) or low_legibility (scored only in the with-low-legibility view); only "
        "certain is scored"
    )
    return v2, changes


def with_low_legibility(v2: Mapping[str, object]) -> dict[str, object]:
    """The view that also scores the low-legibility lines, in every mode they hold."""

    view = copy.deepcopy(dict(v2))
    for image in view["images"]:  # type: ignore[union-attr]
        for line in image["lines"]:
            for mode in MODES:
                if line[mode] == LOW:
                    line[mode] = "certain"
    view["schema"] = f"{v2['schema']}-with-low-legibility"
    return view


def candidate_id(row: Mapping[str, object]) -> str:
    """Stable candidate key on the confirmation page: image id plus the lenient form."""

    return f"{row['image_id']}|{row['lenient_form']}"


def build_v3(
    v2: Mapping[str, object],
    confirmation: Mapping[str, object],
    candidates: list[Mapping[str, object]],
    v2_sha256: str,
    review_sha256: str,
) -> tuple[dict[str, object], dict[str, object]]:
    """Apply the user's text-confirmation answers to v2; return v3 and a change report.

    - ``present`` with corrected text: the user's text, verbatim (``\\n`` or a newline splits
      lines), certain in both modes.
    - ``present`` without text: the user confirmed the text is there, not its exact spelling,
      so the reader's line is certain in lenient (every listed reader shares that lenient form)
      and ``uncertain`` in strict.
    - ``absent``, ``unsure`` or no answer: nothing is added; typed text is reported, not used.
    - per-image missing text: each line verbatim, certain in both modes.
    Duplicates follow the v2 rule (per mode against every line of the image). Low-legibility
    flags of v2 lines are kept."""

    if confirmation.get("schema") != CONFIRM_SCHEMA:
        raise ValueError(f"the confirmation is not {CONFIRM_SCHEMA}")
    for field, name, expected in (
        ("ground_truth_sha256", "ground truth", v2_sha256),
        ("review_sha256", "review", review_sha256),
    ):
        if confirmation.get(field) != expected:
            raise ValueError(f"the confirmation was not made against this {name}")
    by_id = {candidate_id(row): row for row in candidates}
    answers = confirmation.get("candidates", {})
    missing_text = confirmation.get("missing_text", {})
    if not isinstance(answers, dict) or not isinstance(missing_text, dict):
        raise ValueError("candidates and missing_text must be objects")
    if not all(isinstance(entry, dict) for entry in answers.values()):
        raise ValueError("every candidate answer must be an object")
    v3 = copy.deepcopy(dict(v2))
    images = {image["image_id"]: image for image in v3["images"]}  # type: ignore[union-attr]
    stray = sorted({*answers} - {*by_id}) + sorted({*missing_text} - {*images})
    if stray:
        raise ValueError(f"the confirmation names candidates or images not on the page: {stray}")
    report: dict[str, object] = {"added": [], "not_added": [], "unanswered": []}
    seen = {
        image_id: {
            mode: {_form(str(line["text"]), mode) for line in image["lines"]} for mode in MODES
        }
        for image_id, image in images.items()
    }
    for cid, row in by_id.items():
        entry = answers.get(cid) or {}
        answer, text = entry.get("answer"), str(entry.get("text") or "")
        if answer is not None and answer not in CONFIRM_ANSWERS:
            raise ValueError(f"{cid}: unknown answer {answer!r}")
        image_id = str(row["image_id"])
        if answer != "present":
            target = "unanswered" if answer is None else "not_added"
            report[target].append({"candidate": cid, "answer": answer, "typed_text": text})  # type: ignore[union-attr]
            continue
        note = f"text-confirm candidate {cid!r}"
        if _user_parts(text):
            added, merged = _add_parts(
                _user_parts(text), seen[image_id], _ALL_CERTAIN, user_label="present", note=note
            )
        else:
            reader_text = next(iter(row["readers"].values()))  # type: ignore[union-attr]
            added, merged = _add_parts(
                [str(reader_text)],
                seen[image_id],
                {"lenient": "certain", "strict": "uncertain"},
                user_label="present",
                note=f"{note}; reader spelling, not confirmed by the user",
            )
        images[image_id]["lines"].extend(added)
        report["added"].append({"candidate": cid, "lines": added, "merged_duplicates": merged})  # type: ignore[union-attr]
    for image_id, text in sorted(missing_text.items()):
        added, merged = _add_parts(
            _user_parts(str(text)),
            seen[image_id],
            _ALL_CERTAIN,
            user_label="missing_text",
            note="text the user added on the confirmation page",
        )
        images[image_id]["lines"].extend(added)
        report["added"].append({"image_id": image_id, "lines": added, "merged_duplicates": merged})  # type: ignore[union-attr]
    v3["schema"] = "r3-a0-ocr-ground-truth-v3"
    v3["origin"] = (
        f"v2 (sha256 {v2_sha256}) with the user's text-confirmation answers (candidates from "
        f"review sha256 {review_sha256}) applied by scripts/r3_a0/ocr_review.py build_v3"
    )
    return v3, report


_ALL_CERTAIN = dict.fromkeys(MODES, "certain")


def _user_parts(text: str) -> list[str]:
    """User text split on the typed ``\\n`` and on real newlines; empty parts dropped."""

    parts = (part.strip() for chunk in text.split(USER_LINE_BREAK) for part in chunk.split("\n"))
    return [part for part in parts if part]


def _add_parts(
    parts: list[str],
    seen: dict[str, set[str]],
    statuses: Mapping[str, str],
    **fields: str,
) -> tuple[list[dict[str, object]], list[str]]:
    """New lines for ``parts``: a mode whose form is already in ``seen`` becomes
    ``duplicate``; a part duplicate in every mode is not added (returned as merged)."""

    added: list[dict[str, object]] = []
    merged: list[str] = []
    for part in parts:
        status = {
            mode: "duplicate" if _form(part, mode) in seen[mode] else statuses[mode]
            for mode in MODES
        }
        if all(value == "duplicate" for value in status.values()):
            merged.append(part)
            continue
        for mode in MODES:
            seen[mode].add(_form(part, mode))
        added.append({"text": part, **status, **fields})
    return added, merged


def _illegible(labels: Mapping[str, str]) -> list[str]:
    return [key for key, value in labels.items() if value == "illegible"]


def _form(text: str, mode: str) -> str:
    return normalize_lenient(text) if mode == "lenient" else normalize_strict(text)


def _base(key: str) -> str:
    return "|".join(key.split("|")[:3])


def reader_lines(text: str) -> list[str]:
    """Reader output as text lines: markup removed, the no-text answer dropped."""

    parts = (_READER_MARKUP.sub("", part).strip() for part in _READER_LINE_BREAK.split(text))
    return [part for part in parts if part and part != NO_TEXT_ANSWER]


def similarity(a: str, b: str) -> float:
    """1 - Levenshtein distance / longer length (1.0 for two empty strings)."""

    return 1.0 if not a and not b else 1 - levenshtein(a, b) / max(len(a), len(b))


def missing_candidates(
    ground_truth: Mapping[str, object],
    outputs: Mapping[str, Mapping[str, str]],
    misread_similarity: float,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Reader lines with text the ground truth lacks, split into new text and likely misreads.

    A line counts when its lenient form is not part of the image's joined ground-truth text
    (placeholders excluded) and at least two characters are left once every ground-truth line
    is removed from it (``BERNIE KIDS`` against ``Bernie`` leaves ``kids``). The leftover is a
    likely misread when its similarity to the nearest ground-truth line reaches
    ``misread_similarity``. One row per distinct lenient form per image, with every reader
    that returned it."""

    gt_lines: dict[str, list[str]] = {}
    for image in ground_truth["images"]:  # type: ignore[union-attr]
        gt_lines[image["image_id"]] = [
            normalize_lenient(line["text"])
            for line in image["lines"]
            if "placeholder" not in (line["lenient"], line["strict"])
            and normalize_lenient(line["text"])
        ]
    rows: dict[tuple[str, str], dict[str, object]] = {}
    for reader, by_image in outputs.items():
        for image_id, text in by_image.items():
            known = sorted(gt_lines.get(image_id, []), key=len, reverse=True)
            joined = "".join(known)
            for line in reader_lines(text):
                form = normalize_lenient(line)
                residue = form
                for gt_form in known:
                    residue = residue.replace(gt_form, "")
                if len(residue) < 2 or form in joined:
                    continue
                nearest = max(known, key=lambda gt_form: similarity(residue, gt_form), default="")
                row = rows.setdefault(
                    (image_id, form),
                    {
                        "image_id": image_id,
                        "lenient_form": form,
                        "unmatched": residue,
                        "nearest_ground_truth": nearest or None,
                        "similarity": round(similarity(residue, nearest), 3) if nearest else 0.0,
                        "readers": {},
                    },
                )
                row["readers"].setdefault(reader, line)  # type: ignore[union-attr]
    ordered = sorted(rows.values(), key=lambda row: (row["image_id"], row["lenient_form"]))
    new = [row for row in ordered if row["similarity"] < misread_similarity]  # type: ignore[operator]
    return new, [row for row in ordered if row not in new]


def text_without_ground_truth(
    ground_truth: Mapping[str, object], outputs: Mapping[str, Mapping[str, str]]
) -> list[str]:
    """Images where every reader returned text (beyond the no-text answer) but the ground
    truth has no text line (placeholders do not count as text)."""

    with_text = {
        image["image_id"]
        for image in ground_truth["images"]  # type: ignore[union-attr]
        if any(line["lenient"] != "placeholder" for line in image["lines"])
    }
    readers = [
        {image_id for image_id, text in by_image.items() if reader_lines(text)}
        for by_image in outputs.values()
    ]
    common_ids = set.intersection(*readers) if readers else set()
    return sorted(image_id for image_id in common_ids if image_id not in with_text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument(
        "--low-legibility",
        nargs="*",
        required=True,
        metavar="KEY",
        help="b|<image_id>|<v1 line index> keys the user called hard to read (may be empty)",
    )
    parser.add_argument(
        "--reader", nargs=2, action="append", metavar=("NAME", "JSONL"), required=True
    )
    parser.add_argument(
        "--misread-similarity",
        type=float,
        required=True,
        help="a candidate this similar to its nearest ground-truth line is a likely misread",
    )
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    if not 0 < args.misread_similarity <= 1:
        parser.error("--misread-similarity must be in (0, 1]")
    root = args.project_root.resolve(strict=True)
    gt_path = require_inside(root, args.ground_truth)
    v1_sha = sha256_file(gt_path)
    labels_doc = load_json(require_inside(root, args.labels))
    if not isinstance(labels_doc, dict) or labels_doc.get("ground_truth_sha256") != v1_sha:
        raise SystemExit("the user labels were not made against this ground truth")
    out = require_inside(root, args.out_dir)
    v2, changes = build_v2(
        load_json(gt_path),  # type: ignore[arg-type]
        labels_doc["labels"],
        v1_sha,
        set(args.low_legibility),
    )
    outputs = {name: read_outputs(require_inside(root, Path(raw)))[0] for name, raw in args.reader}
    out.mkdir(parents=True, exist_ok=False)
    for name, document in (
        ("ocr-ground-truth-v2.json", v2),
        ("ocr-ground-truth-v2-with-low-legibility.json", with_low_legibility(v2)),
    ):
        # LF on every platform, so the tracked copy hashes the same on Windows and Linux.
        (out / name).write_text(
            json.dumps(document, indent=1, ensure_ascii=False) + "\n", "utf-8", newline="\n"
        )
        print(name, sha256_file(out / name))
    new, misreads = missing_candidates(v2, outputs, args.misread_similarity)
    review = {
        "v1_sha256": v1_sha,
        "misread_similarity": args.misread_similarity,
        "changes": changes,
        "missing_candidates": new,
        "likely_misreads": misreads,
        "text_without_ground_truth": text_without_ground_truth(v2, outputs),
        "reader_images": {name: sorted(by_image) for name, by_image in outputs.items()},
    }
    (out / "review.json").write_text(
        json.dumps(review, indent=1, ensure_ascii=False), "utf-8", newline="\n"
    )
    print("changes", len(changes), "candidates", len(new), "likely misreads", len(misreads))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

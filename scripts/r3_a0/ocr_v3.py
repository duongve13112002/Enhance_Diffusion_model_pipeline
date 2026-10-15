"""R3-PHASE-A0 item b: ground truth v3 from the user's text-confirmation answers.

The page's text field was used in different ways (a comment, the true text at a misread box),
so a typed field is never applied by itself: every typed field and every missing-text entry
needs an entry in a hash-bound interpretation file (``r3-a0-text-confirm-interpretation-v1``,
decision 368), and anything typed without one is refused. Rules:

- ``comment`` + ``present``: the reader's line is added with ``text_unknown`` in both modes
  (never scored; the text exists, for leak checks), the comment kept verbatim. ``comment``
  with another answer: the comment is kept as an image note, no line.
- ``true_text_at_box`` (answer ``absent``: the reading is wrong, the field is the text at that
  box): one line per group of overlapping reader boxes of the same user text (IoU at or above
  the interpretation's ``overlap_iou`` merges); a text with more than one such line is a
  repeated pattern (``repeated_pattern`` in both modes, scored only in the with-flagged view).
  A line whose text equals a v2 line of the image at the same place is not added; with no v2
  box to compare, the interpretation must say whether the box is that line's place
  (``same_place_as_v2_line``: not added) or the v2 line is another copy of a repeated text
  (``repeats_v2_line``: kept, ``repeated_pattern``), else refused. ``ground_truth_text``
  replaces the typed text (decision 372: the user's spelling slips); the entry repeats the
  typed text as ``user_text`` and gives a ``note``, both kept on the line.
  A candidate without a reader box adds a position-less line only when its text has no boxed
  line at all.
- ``present`` with no text: the reader's line, lenient ``certain``, strict ``uncertain``.
- ``unread_han_nom_text`` (missing text): the image is flagged, the text kept as a note.
- ``absent`` or ``unsure`` with no text, or no answer: nothing.

Positions are fractions of the image width and height (the reader's ``input_size`` divided
out), so boxes of runs with different input sizes compare directly.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence

from common import normalize_lenient
from ocr_boxes import boxes_for_ground_truth
from ocr_positions import iou
from ocr_review import (
    CONFIRM_ANSWERS,
    CONFIRM_SCHEMA,
    LOW,
    MODES,
    _add_parts,
    _form,
    candidate_id,
    similarity,
)

# protocol-bound: the interpretation file written for decision 368
INTERPRETATION_SCHEMA = "r3-a0-text-confirm-interpretation-v1"
FIELD_USES = ("comment", "true_text_at_box")
IMAGE_USES = ("unread_han_nom_text",)
TEXT_UNKNOWN = "text_unknown"
REPEATED = "repeated_pattern"
FLAGGED = (LOW, REPEATED)  # statuses the with-flagged view scores


def _unit(box: Sequence[float], size: Sequence[int]) -> list[float]:
    return [box[0] / size[0], box[1] / size[1], box[2] / size[0], box[3] / size[1]]


def _check(
    confirmation: Mapping[str, object],
    interpretation: Mapping[str, object],
    v2_sha256: str,
    review_sha256: str,
    confirmation_sha256: str,
) -> float:
    if confirmation.get("schema") != CONFIRM_SCHEMA:
        raise ValueError(f"the confirmation is not {CONFIRM_SCHEMA}")
    for field, name, expected in (
        ("ground_truth_sha256", "ground truth", v2_sha256),
        ("review_sha256", "review", review_sha256),
    ):
        if confirmation.get(field) != expected:
            raise ValueError(f"the confirmation was not made against this {name}")
    if interpretation.get("schema") != INTERPRETATION_SCHEMA:
        raise ValueError(f"the interpretation is not {INTERPRETATION_SCHEMA}")
    if interpretation.get("confirmation_sha256") != confirmation_sha256:
        raise ValueError("the interpretation was not written for this confirmation")
    overlap = interpretation.get("overlap_iou")
    if isinstance(overlap, bool) or not isinstance(overlap, int | float) or not 0 < overlap <= 1:
        raise ValueError("overlap_iou must be a number in (0, 1]")
    for name in ("candidates", "missing_text"):
        if not isinstance(confirmation.get(name, {}), dict):
            raise ValueError(f"confirmation {name} must be an object")
    for name in ("candidate_fields", "missing_text"):
        entries = interpretation.get(name)
        if not isinstance(entries, dict) or not all(isinstance(e, dict) for e in entries.values()):
            raise ValueError(f"interpretation {name} must map keys to objects")
    return float(overlap)


def build_v3(
    v2: Mapping[str, object],
    confirmation: Mapping[str, object],
    interpretation: Mapping[str, object],
    candidates: Sequence[Mapping[str, object]],
    located: Sequence[Mapping[str, object]],
    boxed: Mapping[str, Mapping[str, Mapping[str, object]]],
    *,
    v2_sha256: str,
    review_sha256: str,
    confirmation_sha256: str,
    interpretation_sha256: str,
    boxed_runs: Mapping[str, Mapping[str, str]],
) -> tuple[dict[str, object], dict[str, object]]:
    """v3 and a change report. ``located`` is ``ocr_boxes.locate(candidates, boxed)``.

    ``boxed_runs`` names each boxed reader's run (``path`` under the project root and
    ``sha256``); both it and ``interpretation_sha256`` are bound in ``origin`` and the report.
    """

    if set(boxed_runs) != set(boxed):
        raise ValueError("boxed_runs must name exactly the boxed readers")
    overlap = _check(confirmation, interpretation, v2_sha256, review_sha256, confirmation_sha256)
    answers: dict = confirmation.get("candidates", {})  # type: ignore[assignment]
    missing: dict = confirmation.get("missing_text", {})  # type: ignore[assignment]
    fields: dict = interpretation["candidate_fields"]  # type: ignore[assignment]
    image_uses: dict = interpretation["missing_text"]  # type: ignore[assignment]
    by_id = {candidate_id(row): row for row in candidates}
    places = {f"{entry['image_id']}|{entry['lenient_form']}": entry for entry in located}
    if set(places) != set(by_id):
        raise ValueError("located rows do not match the candidates")
    v3 = copy.deepcopy(dict(v2))
    images = {image["image_id"]: image for image in v3["images"]}  # type: ignore[union-attr]
    stray = sorted({*answers} - {*by_id}) + sorted({*missing} - {*images})
    if stray:
        raise ValueError(f"the confirmation names candidates or images not on the page: {stray}")
    if not all(isinstance(entry, dict) for entry in answers.values()):
        raise ValueError("every candidate answer must be an object")
    typed = {cid for cid, entry in answers.items() if str(entry.get("text") or "").strip()}
    if typed != set(fields):
        raise ValueError(
            f"typed fields need exactly one interpretation each: uninterpreted "
            f"{sorted(typed - set(fields))}, interpreted but not typed "
            f"{sorted(set(fields) - typed)}"
        )
    if set(missing) != set(image_uses):
        raise ValueError("every missing-text entry needs an interpretation, and no other")
    report: dict[str, list] = {
        "added": [],
        "notes": [],
        "not_added": [],
        "unanswered": [],
        "same_place_as_v2": [],
        "repeated_pattern": [],
    }
    seen = {
        image_id: {
            mode: {_form(str(line["text"]), mode) for line in image["lines"]} for mode in MODES
        }
        for image_id, image in images.items()
    }
    groups: dict[tuple[str, str], list[str]] = {}  # (image, user text) -> candidate ids
    for cid, row in by_id.items():
        entry = answers.get(cid) or {}
        answer, text = entry.get("answer"), str(entry.get("text") or "").strip()
        if answer is not None and answer not in CONFIRM_ANSWERS:
            raise ValueError(f"{cid}: unknown answer {answer!r}")
        image = images[str(row["image_id"])]
        reader_text = str(next(iter(row["readers"].values())))  # type: ignore[union-attr]
        use = fields.get(cid, {}).get("use") if text else None
        if text and use not in FIELD_USES:
            raise ValueError(f"{cid}: unknown field use {use!r}")
        field = fields.get(cid, {})
        for key in ("same_place_as_v2_line", "repeats_v2_line", "ground_truth_text"):
            if use != "true_text_at_box" and key in field:
                raise ValueError(f"{cid}: {key} applies to true_text_at_box only")
        if "ground_truth_text" in field:
            corrected, user_text = field["ground_truth_text"], field.get("user_text")
            if not isinstance(corrected, str) or not corrected.strip():
                raise ValueError(f"{cid}: ground_truth_text must be a non-empty string")
            if user_text != text:
                raise ValueError(f"{cid}: user_text must repeat the typed text {text!r}")
            if not isinstance(field.get("note"), str) or not field["note"].strip():
                raise ValueError(f"{cid}: a ground_truth_text needs a note giving its source")
        if use == "comment" and answer == "present":
            line = {
                "text": reader_text,
                **dict.fromkeys(MODES, TEXT_UNKNOWN),
                TEXT_UNKNOWN: True,
                "user_label": "present",
                "user_comment": text,
                "note": f"text-confirm candidate {cid!r}: present, exact text unknown",
            }
            image["lines"].append(line)
            report["added"].append({"candidate": cid, "rule": "comment", "lines": [line]})
        elif use == "comment":
            note = {"candidate": cid, "answer": answer, "user_comment": text}
            image.setdefault("notes", []).append(note)
            report["notes"].append(note)
        elif use == "true_text_at_box":
            if answer != "absent":
                raise ValueError(f"{cid}: true_text_at_box needs the answer absent, not {answer!r}")
            truth = str(field.get("ground_truth_text", text)).strip()
            groups.setdefault((str(row["image_id"]), truth), []).append(cid)
        elif answer == "present":
            added, merged = _add_parts(
                [reader_text],
                seen[str(row["image_id"])],
                {"lenient": "certain", "strict": "uncertain"},
                user_label="present",
                note=f"text-confirm candidate {cid!r}; reader spelling, not confirmed by the user",
            )
            image["lines"].extend(added)
            report["added"].append(
                {"candidate": cid, "rule": "present", "lines": added, "merged_duplicates": merged}
            )
        else:
            target = "unanswered" if answer is None else "not_added"
            report[target].append({"candidate": cid, "answer": answer})
    for (image_id, text), cids in sorted(groups.items()):
        _add_true_text(images[image_id], text, cids, places, fields, boxed, overlap, report)
    for image_id, entry in sorted(image_uses.items()):
        if entry.get("use") not in IMAGE_USES:
            raise ValueError(f"{image_id}: unknown missing-text use {entry.get('use')!r}")
        images[image_id][entry["use"]] = True
        note = {"missing_text": missing[image_id], "use": entry["use"]}
        images[image_id].setdefault("notes", []).append(note)
        report["notes"].append({"image_id": image_id, **note})
    v3["schema"] = "r3-a0-ocr-ground-truth-v3"
    runs = ", ".join(
        f"{name} {run['path']} (sha256 {run['sha256']})" for name, run in sorted(boxed_runs.items())
    )
    v3["origin"] = (
        f"v2 (sha256 {v2_sha256}) with the user's text-confirmation answers (sha256 "
        f"{confirmation_sha256}; candidates from review sha256 {review_sha256}) interpreted "
        f"per decisions 368 and 372 (interpretation sha256 {interpretation_sha256}; reader "
        f"boxes from {runs}) by scripts/r3_a0/ocr_v3.py"
    )
    v3["line_fields"] = (
        f"{v2['line_fields']}; text_unknown (text present, exact text unknown: never scored, "
        "counts for leak checks) and repeated_pattern (one line per non-overlapping box of a "
        "repeated text: scored only in the with-flagged view); position = reader box as "
        "fractions of the image width and height"
    )
    inputs = {
        "v2_sha256": v2_sha256,
        "review_sha256": review_sha256,
        "confirmation_sha256": confirmation_sha256,
        "interpretation_sha256": interpretation_sha256,
        "boxed_runs": {name: dict(run) for name, run in sorted(boxed_runs.items())},
    }
    return v3, {"inputs": inputs, **report}


def _add_true_text(
    image: dict,
    text: str,
    cids: list[str],
    places: Mapping[str, Mapping[str, object]],
    fields: Mapping[str, Mapping[str, object]],
    boxed: Mapping[str, Mapping[str, Mapping[str, object]]],
    overlap: float,
    report: dict[str, list],
) -> None:
    """One line per cluster of overlapping boxes of ``text`` (see the module rules)."""

    boxes: list[tuple[str, list[float]]] = []
    unplaced: list[str] = []
    for cid in cids:
        found = [
            _unit(box, place["input_size"])
            for place in places[cid]["readers"].values()  # type: ignore[union-attr]
            if place["status"] == "found"
            for box in place["boxes"]
        ]
        boxes += [(cid, box) for box in found]
        if not found:
            unplaced.append(cid)
    clusters: list[tuple[list[str], list[float]]] = []
    for cid, box in boxes:
        hits = [c for c in clusters if iou(c[1], box) >= overlap]
        members, union = [cid], box
        for hit in hits:
            clusters.remove(hit)
            members += hit[0]
            union = [
                min(union[0], hit[1][0]),
                min(union[1], hit[1][1]),
                max(union[2], hit[1][2]),
                max(union[3], hit[1][3]),
            ]
        clusters.append((sorted(set(members)), union))
    form = normalize_lenient(text)
    same = [
        line
        for line in image["lines"]
        if normalize_lenient(str(line["text"])) == form and line["lenient"] != "placeholder"
    ]
    repeats = {fields[cid].get("repeats_v2_line") for cid in cids} - {None}
    unknown = repeats - {line["text"] for line in same}
    if unknown:
        raise ValueError(
            f"{cids}: repeats_v2_line {sorted(unknown)} is no v2 line equal to {text!r}"
        )
    kept: list[tuple[list[str], list[float] | None]] = []
    for members, union in clusters:
        dropped = None
        for line in same:
            v2_boxes = [
                _unit(box, record["input_size"])
                for rows in boxed.values()
                if (record := rows.get(image["image_id"])) and record["lines"]
                for box in boxes_for_ground_truth(record["lines"], str(line["text"]))
            ]
            stated = {fields[cid].get("same_place_as_v2_line") for cid in members}
            if v2_boxes and any(iou(union, box) >= overlap for box in v2_boxes):
                dropped = {"by": "box overlap", "v2_line": line["text"]}
                break
            if not v2_boxes and line["text"] in stated:
                dropped = {"by": "interpretation", "v2_line": line["text"]}
                break
            if not v2_boxes and line["text"] in repeats:
                continue  # the v2 line is another copy of the pattern; this box is kept
            if not v2_boxes:
                raise ValueError(
                    f"{members}: {text!r} equals v2 line {line['text']!r}, which has no box; "
                    "the interpretation must state same_place_as_v2_line or repeats_v2_line"
                )
        if dropped:
            report["same_place_as_v2"].append({"candidates": members, "text": text, **dropped})
        else:
            kept.append((members, union))
    if not clusters and unplaced and not same:
        kept.append((unplaced, None))
    repeated = len(kept) > 1 or bool(kept and repeats)
    status = REPEATED if repeated else "certain"
    lines = []
    for members, union in kept:
        line = {
            "text": text,
            **dict.fromkeys(MODES, status),
            "user_label": "absent_with_true_text",
            "candidates": members,
            "position": None if union is None else [round(v, 4) for v in union],
            "note": "the user's text at the reader box of a misread (decision 368)",
        }
        corrections = [fields[cid] for cid in members if "ground_truth_text" in fields[cid]]
        if corrections:
            line["user_text"] = sorted({str(field["user_text"]) for field in corrections})
            notes = sorted({str(field["note"]) for field in corrections})
            line["note"] = "; ".join(["the reader box of a misread (decision 368)", *notes])
        if repeated:
            line[REPEATED] = True
        lines.append(line)
    image["lines"].extend(lines)
    nearest = max(
        (
            str(line["text"])
            for line in image["lines"]
            if line.get("user_label") != "absent_with_true_text"
        ),
        key=lambda other: similarity(form, normalize_lenient(other)),
        default=None,
    )
    entry = {
        "image_id": image["image_id"],
        "text": text,
        "candidates": cids,
        "lines": len(lines),
        "unplaced_candidates": unplaced,
        "nearest_existing_line": nearest,
        "nearest_similarity": (
            None if nearest is None else round(similarity(form, normalize_lenient(nearest)), 3)
        ),
    }
    if lines:  # a text whose every box is a v2 line is reported under same_place_as_v2 only
        report["repeated_pattern" if repeated else "added"].append(
            {"rule": "true_text_at_box", **entry}
        )


def with_flagged(v3: Mapping[str, object]) -> dict[str, object]:
    """The view that also scores low-legibility and repeated-pattern lines."""

    view = copy.deepcopy(dict(v3))
    for image in view["images"]:  # type: ignore[union-attr]
        for line in image["lines"]:
            for mode in MODES:
                if line[mode] in FLAGGED:
                    line[mode] = "certain"
    view["schema"] = f"{v3['schema']}-with-flagged"
    return view

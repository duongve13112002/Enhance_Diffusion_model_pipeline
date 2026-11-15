"""Compare the two LMF-1 label sets (T-LANG-MODEL-FIRST, S3 prep, ``LABELLING_GUIDE.md``).

``python compare_labels.py [OUT_DIR]`` writes ``label_comparison.json`` (default: next to this
file). ``compare()`` returns the same bytes for a test. Inputs are ``dev.jsonl`` and
``heldout.jsonl`` (first labeller, with offsets) and ``second_labels_gemini.jsonl`` (second
labeller, text only). Run with the project ``.venv`` interpreter only; no network, no model call.

Granularity differs between labellers ("两个苹果" as one count item or as a count plus a noun), so
the comparison is semantic, never textual:

- polarity: a character both labellers cover must carry the same class (negated, removal or
  affirmative); every negated or removal cue of one set must be covered by the same class in the
  other;
- counts: the multiset of ``(value, unit, value_high)`` and its exact NFC noun bindings;
- images: the multiset of ``index``.

A row where any of these differ is dropped from scoring and listed with both readings. A different
count ``basis`` is listed as a soft note only (the guide drops on value and unit). Rows that carry a
``skip`` or a text the prompt does not contain exactly once are listed and dropped as well.
"""

from __future__ import annotations

import hashlib
import json
import sys
import unicodedata
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
FIRST_FILES = ("dev.jsonl", "heldout.jsonl")
SECOND_FILE = "second_labels_gemini.jsonl"
OUTPUT_FILE = "label_comparison.json"
_CLASS = {"wanted": "A", "count": "A", "image": "A", "negated": "N", "removal": "R"}


def _read_jsonl(data: bytes) -> list[dict[str, Any]]:
    # The second labeller's file starts with a byte-order mark; the stored bytes keep it.
    text = data.decode("utf-8-sig")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def _find(prompt: str, needle: str) -> list[int]:
    """Every start of ``needle`` in ``prompt`` (exact, else after NFC normalisation)."""

    for haystack, target in ((prompt, needle), (unicodedata.normalize("NFC", prompt), needle)):
        found, at = [], haystack.find(target)
        while at >= 0 and target:
            found.append(at)
            at = haystack.find(target, at + 1)
        if found:
            return found
    return []


def _first_spans(row: dict[str, Any]) -> list[tuple[str, int, int, int, int]]:
    """``(class, start, end, cue_start, cue_end)`` per item of the first labeller."""

    spans = []
    for item in row["items"]:
        cue = (item.get("cue_start", item["start"]), item.get("cue_end", item["end"]))
        spans.append((_CLASS[item["role"]], item["start"], item["end"], *cue))
    return spans


def _second_spans(
    row: dict[str, Any], prompt: str, problems: list[str]
) -> list[tuple[str, int, int, int, int]]:
    spans = []
    for item in row.get("items", []):
        starts = _find(prompt, item["text"])
        if len(starts) != 1:
            problems.append(f"text {item['text']!r} occurs {len(starts)} times")
            continue
        start = starts[0]
        end = start + len(item["text"])
        cue = item.get("cue")
        at = item["text"].find(cue) if cue else -1
        cue_span = (start + at, start + at + len(cue)) if at >= 0 else (start, end)
        spans.append((_CLASS[item["role"]], start, end, *cue_span))
    return spans


def _classes(spans: list[tuple[str, int, int, int, int]]) -> dict[int, str]:
    """Class per character; a negated or removal class wins an overlap (it is the safety side)."""

    marks: dict[int, str] = {}
    for kind, start, end, _cue_start, _cue_end in spans:
        for position in range(start, end):
            if marks.get(position) in ("N", "R") and kind == "A":
                continue
            marks[position] = kind
    return marks


def _polarity_conflicts(
    prompt: str,
    ours: list[tuple[str, int, int, int, int]],
    theirs: list[tuple[str, int, int, int, int]],
) -> list[str]:
    mine, other = _classes(ours), _classes(theirs)
    conflicts = []
    for name, _left, right, spans in (
        ("first", mine, other, ours),
        ("second", other, mine, theirs),
    ):
        for kind, _start, _end, cue_start, cue_end in spans:
            if kind not in ("N", "R"):
                continue
            cue = prompt[cue_start:cue_end]
            if any(
                right.get(p) != kind for p in range(cue_start, cue_end) if not prompt[p].isspace()
            ):
                conflicts.append(f"{name} labeller's {kind} cue {cue!r} is not read the same")
    shared = sorted(
        p for p in mine if p in other and mine[p] != other[p] and not prompt[p].isspace()
    )
    if shared:
        conflicts.append(f"classes differ on {prompt[shared[0] : shared[-1] + 1]!r}")
    return conflicts


def _counts(items: list[dict[str, Any]]) -> list[tuple[int, str, int | None]]:
    return sorted(
        (c["value"], c["unit"], c.get("value_high"))
        for c in (item["count"] for item in items if "count" in item)
    )


def noun_quote(prompt: str, quote: object) -> str:
    """Bind an explicit gold quote exactly once after NFC; never infer a noun."""
    if not isinstance(quote, str) or not quote:
        raise ValueError("count noun_quote must be a nonempty string")
    target = unicodedata.normalize("NFC", quote)
    text = unicodedata.normalize("NFC", prompt)
    occurrences = 0
    at = text.find(target)
    while at >= 0:
        occurrences += 1
        at = text.find(target, at + 1)
    if occurrences != 1:
        raise ValueError(f"count noun_quote {quote!r} occurs {occurrences} times after NFC")
    return target


def _count_nouns(
    items: list[dict[str, Any]], prompt: str, side: str, problems: list[str]
) -> list[tuple[int, str, int | None, str]]:
    bindings = []
    for item in items:
        if "count" not in item:
            continue
        count = item["count"]
        try:
            noun = noun_quote(prompt, count.get("noun_quote"))
        except ValueError as exc:
            problems.append(f"{side} labeller: {exc}")
            continue
        bindings.append((count["value"], count["unit"], count.get("value_high"), noun))
    return sorted(bindings, key=repr)


def _bases(items: list[dict[str, Any]]) -> list[str]:
    return sorted(item["count"]["basis"] for item in items if "count" in item)


def _images(items: list[dict[str, Any]]) -> list[int]:
    return sorted(item["image"]["index"] for item in items if "image" in item)


def _brief(items: list[dict[str, Any]]) -> list[str]:
    out = []
    for item in items:
        part = f"{item['role']}:{item['text']}"
        if "cue" in item:
            part += f" [cue {item['cue']}]"
        if "count" in item:
            c = item["count"]
            high = f"-{c['value_high']}" if "value_high" in c else ""
            part += f" [{c['basis']} {c['value']}{high} {c['unit']}]"
        if "image" in item:
            part += f" [image {item['image']['index']}]"
        out.append(part)
    return out


def compare(directory: Path = HERE) -> bytes:
    first_rows = [r for name in FIRST_FILES for r in _read_jsonl((directory / name).read_bytes())]
    second_bytes = (directory / SECOND_FILE).read_bytes()
    second = {r["id"]: r for r in _read_jsonl(second_bytes)}
    first_ids = [r["id"] for r in first_rows]
    dropped, agreed, notes, wording, skipped = [], [], [], [], []
    per_language: dict[str, dict[str, int]] = {}
    for row in first_rows:
        other = second.get(row["id"])
        reasons: list[str] = []
        if other is None:
            reasons.append("no second reading")
        elif "skip" in other:
            skipped.append({"id": row["id"], "reason": other["skip"]})
            reasons.append(f"second labeller skipped: {other['skip']}")
        else:
            prompt = row["prompt"]
            problems: list[str] = []
            theirs = _second_spans(other, prompt, problems)
            reasons.extend(problems)
            reasons.extend(_polarity_conflicts(prompt, _first_spans(row), theirs))
            if _counts(row["items"]) != _counts(other["items"]):
                reasons.append("count value or unit differs")
            elif _bases(row["items"]) != _bases(other["items"]):
                notes.append({"id": row["id"], "note": "count basis differs (soft, not dropped)"})
            first_nouns = _count_nouns(row["items"], prompt, "first", reasons)
            second_nouns = _count_nouns(other["items"], prompt, "second", reasons)
            if first_nouns != second_nouns:
                reasons.append("count noun quote differs")
            if _images(row["items"]) != _images(other["items"]):
                reasons.append("image index differs")
        if other is not None and (
            other.get("wording") or any(i.get("wording") for i in other.get("items", []))
        ):
            wording.append({"id": row["id"], "wording": other.get("wording")})
        for lang in row["langs"]:
            stats = per_language.setdefault(lang, {"rows": 0, "agreed": 0})
            stats["rows"] += 1
            stats["agreed"] += not reasons
        if reasons:
            dropped.append(
                {
                    "id": row["id"],
                    "langs": row["langs"],
                    "prompt": row["prompt"],
                    "reasons": reasons,
                    "first": _brief(row["items"]),
                    "second": _brief(other["items"]) if other and "items" in other else None,
                }
            )
        else:
            agreed.append(row["id"])
    report = {
        "set": "LMF-1",
        "second_labeller": "gemini via agy, job lmf1-label-2 (decision 578)",
        "inputs": {
            **{n: hashlib.sha256((directory / n).read_bytes()).hexdigest() for n in FIRST_FILES},
            SECOND_FILE: hashlib.sha256(second_bytes).hexdigest(),
        },
        "rows_compared": len(first_rows),
        "rows_without_second_reading": sorted(set(first_ids) - set(second)),
        "second_reading_ids_not_in_set": sorted(set(second) - set(first_ids)),
        "agreed_rows": len(agreed),
        "dropped_rows": len(dropped),
        "per_language": {
            lang: {**stats, "agreement": round(stats["agreed"] / stats["rows"], 4)}
            for lang, stats in sorted(per_language.items())
        },
        "wording_remarks": wording,
        "skipped": skipped,
        "soft_notes": notes,
        "dropped": dropped,
        "scored_ids": agreed,
    }
    return (json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()


def main() -> None:
    out = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE
    data = compare()
    (out / OUTPUT_FILE).write_bytes(data)
    report = json.loads(data)
    print(
        OUTPUT_FILE, len(data), "agreed", report["agreed_rows"], "dropped", report["dropped_rows"]
    )


if __name__ == "__main__":
    main()

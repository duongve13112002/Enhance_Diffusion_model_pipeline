"""Overlap check of queryset-set2.csv against every earlier set (stdlib only; no model, no network).

Usage: python -B -I check_overlap.py <worktree root>

A set2 query overlaps when its key equals the key of any v1 query (``query`` or
``normalized_query``), context query, window prompt or concept preferred label, or the key of
another set2 query. Key: NFC, casefold, accent fold (NFD, combining marks removed, ``đ`` -> ``d``),
punctuation removed, whitespace collapsed. Exits 1 unless the overlap count is 0.
"""

import csv
import hashlib
import sys
import unicodedata
from pathlib import Path

root = Path(sys.argv[1])
SET2 = root / "evaluation-data/r3-concept-route-a-set2/queryset-set2.csv"
SOURCES = {
    "v1": (root / "evaluation-data/r3-cosine-calib/queryset-v1.csv", ("query", "normalized_query")),
    "context": (root / "evaluation-data/r3-concept-route-a/context-queries-v1.csv", ("query",)),
    "window": (root / "evaluation-data/r3-concept-route-a/window-prompts-v1.csv", ("prompt",)),
    "labels": (root / "evaluation-data/r3-concept-route-a/concept-texts-v1.csv", ("preferred_label",)),
}


def key(text: str) -> str:
    text = unicodedata.normalize("NFC", text).casefold().replace("đ", "d")
    text = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
    text = "".join(c if not unicodedata.category(c).startswith(("P", "S")) else " " for c in text)
    return " ".join(text.split())


def read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


data = SET2.read_bytes()
assert b"\r" not in data, "CRLF found"
rows = read(SET2)
seen: dict[str, str] = {}
for name, (path, columns) in SOURCES.items():
    for row in read(path):
        for column in columns:
            seen.setdefault(key(row[column]), f"{name}:{row.get('query_id') or row.get('case_id') or row.get('concept_id')}")

overlaps: list[tuple[str, str, str]] = []
inside: dict[str, str] = {}
for row in rows:
    k = key(row["query"])
    if k in seen:
        overlaps.append((row["query_id"], row["query"], seen[k]))
    if k in inside:
        overlaps.append((row["query_id"], row["query"], f"set2:{inside[k]}"))
    inside.setdefault(k, row["query_id"])

print(f"rows={len(rows)} sources=" + ",".join(f"{n}:{len(read(p))}" for n, (p, _) in SOURCES.items()))
print(f"set2_sha256_lf={hashlib.sha256(data).hexdigest()}")
for item in overlaps:
    print("OVERLAP", *item)
print(f"overlap_count={len(overlaps)}")
sys.exit(1 if overlaps else 0)

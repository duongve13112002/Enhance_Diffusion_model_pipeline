"""The LMF-1 multilingual label set (T-LANG-MODEL-FIRST S1): shape, offsets and pins.

The set is data, not code under test: this checks that it is what the manifest says (hashes, row
counts), that every labelled span is the prompt text at its offsets, and that the development and
held-out rows are disjoint. It is still ``draft-unfrozen`` until the PM's second labeller finishes.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

SET = Path(__file__).resolve().parents[1] / "fixtures" / "lmf1"
FILES = ("dev.jsonl", "heldout.jsonl", "construction.jsonl")
UNCOVERED = {"tr", "pl", "sv", "cs", "ar", "hi"}
COVERED = {"en", "vi", "zh", "de", "es", "fr", "it", "id", "nl", "pt"}


def rows(name: str) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in (SET / name).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def manifest() -> dict[str, Any]:
    return json.loads((SET / "manifest.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", FILES)
def test_the_files_match_the_manifest_pins(name: str) -> None:
    pinned = manifest()["files"][name]
    data = (SET / name).read_bytes()
    assert hashlib.sha256(data).hexdigest() == pinned["sha256"]
    assert len(rows(name)) == pinned["rows"]


def test_the_set_is_unfrozen_until_a_second_labeller_signs() -> None:
    document = manifest()
    assert document["status"] == "draft-unfrozen" and document["frozen_by"] is None


@pytest.mark.parametrize("name", FILES)
def test_every_labelled_span_is_the_prompt_text_at_its_offsets(name: str) -> None:
    for row in rows(name):
        prompt = str(row["prompt"])
        spans = [tuple(span) for span in row["item_spans"]]
        assert len(spans) == len(row["items"])
        for item in row["items"]:
            assert prompt[item["start"] : item["end"]] == item["text"], row["id"]
            if "cue" in item:
                assert prompt[item["cue_start"] : item["cue_end"]] == item["cue"], row["id"]
            assert item["polarity"] in {"affirmative", "negative"}, row["id"]


def test_development_and_held_out_rows_are_disjoint() -> None:
    dev = {str(row["prompt"]) for row in rows("dev.jsonl")}
    held = {str(row["prompt"]) for row in rows("heldout.jsonl")}
    assert dev.isdisjoint(held)
    ids = [str(row["id"]) for name in FILES for row in rows(name)]
    assert len(ids) == len(set(ids))


def test_the_held_out_set_covers_every_uncovered_language_and_the_covered_ones() -> None:
    languages = {lang for row in rows("heldout.jsonl") for lang in row["langs"]}
    assert languages >= UNCOVERED
    assert len(COVERED & languages) >= 5
    mixed = [row for row in rows("heldout.jsonl") if len(row["langs"]) > 1]
    messy = [row for row in rows("heldout.jsonl") if row["messy"]]
    assert len(mixed) >= 10 and len(messy) >= 10

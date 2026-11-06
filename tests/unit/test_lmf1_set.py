"""The LMF-1 multilingual label set (T-LANG-MODEL-FIRST S1): shape, offsets and pins.

The set is data, not code under test: this checks that it is what the manifest says (hashes, row
counts), that every labelled span is the prompt text at its offsets, and that the development and
held-out rows are disjoint. It is ``ready-to-freeze`` (both labellers done, the comparison pinned);
only the PM's freeze step sets ``frozen``.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

SET = Path(__file__).resolve().parents[1] / "fixtures" / "lmf1"
FILES = ("dev.jsonl", "heldout.jsonl", "construction.jsonl")
PINNED_EXTRA = ("second_labels_gemini.jsonl", "label_comparison.json")


def _load_compare_labels() -> Any:
    spec = importlib.util.spec_from_file_location("lmf1_compare_labels", SET / "compare_labels.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


compare_labels = _load_compare_labels()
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


@pytest.mark.parametrize("name", PINNED_EXTRA)
def test_the_second_labelling_files_match_the_manifest_pins(name: str) -> None:
    pinned = manifest()["files"][name]
    assert hashlib.sha256((SET / name).read_bytes()).hexdigest() == pinned["sha256"]


def test_the_set_is_ready_to_freeze_and_only_the_pm_step_makes_it_frozen() -> None:
    """``ready-to-freeze`` until the PM's freeze step; a frozen manifest must name who froze it."""

    document = manifest()
    assert document["status"] in {"ready-to-freeze", "frozen"}
    if document["status"] == "ready-to-freeze":
        assert document["frozen_by"] is None
    else:
        assert document["frozen_by"]
    provenance = document["second_labels"]
    assert provenance["labeller"] == "Gemini via agy" and provenance["job"] == "lmf1-label-2"
    assert len(provenance["received_sha256"]) == 64


def test_the_comparison_report_is_what_the_script_computes_from_the_pinned_files() -> None:
    assert compare_labels.compare(SET) == (SET / "label_comparison.json").read_bytes()


def test_every_first_labelled_row_has_a_second_reading_and_the_report_lists_the_drops() -> None:
    report = json.loads((SET / "label_comparison.json").read_text(encoding="utf-8"))
    first = [row["id"] for name in ("dev.jsonl", "heldout.jsonl") for row in rows(name)]
    assert report["rows_compared"] == len(first) == 84
    assert not report["rows_without_second_reading"]
    assert not report["second_reading_ids_not_in_set"]
    assert sorted(report["scored_ids"] + [d["id"] for d in report["dropped"]]) == sorted(first)
    assert report["agreed_rows"] == len(report["scored_ids"])
    for drop in report["dropped"]:
        assert drop["reasons"] and drop["first"] and "second" in drop
    languages = {lang for row in report["per_language"] for lang in [row]}
    assert languages >= UNCOVERED | COVERED


def second_rows() -> list[dict[str, Any]]:
    return compare_labels._read_jsonl((SET / "second_labels_gemini.jsonl").read_bytes())


def compared(tmp_path: Path, mutate: Any) -> dict[str, Any]:
    """The comparison report after ``mutate`` changed the second labeller's rows (by id)."""

    for name in ("dev.jsonl", "heldout.jsonl"):
        (tmp_path / name).write_bytes((SET / name).read_bytes())
    changed = second_rows()
    mutate({row["id"]: row for row in changed})
    (tmp_path / "second_labels_gemini.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in changed), encoding="utf-8"
    )
    return json.loads(compare_labels.compare(tmp_path))


def dropped_ids(report: dict[str, Any]) -> list[str]:
    return [drop["id"] for drop in report["dropped"]]


def test_the_comparison_agrees_with_itself_on_an_unchanged_copy(tmp_path: Path) -> None:
    report = compared(tmp_path, lambda by_id: None)
    assert report["dropped_rows"] == 0 and report["agreed_rows"] == 84


@pytest.mark.parametrize(
    ("row_id", "mutation"),
    [
        ("dev-en-01", lambda row: row["items"][1].update(role="wanted")),
        ("dev-de-01", lambda row: row["items"].pop(1)),
        ("ho-tr-03", lambda row: row["items"][0].update(role="negated")),
        ("ho-tr-03", lambda row: row["items"].pop(0)),
        ("dev-es-01", lambda row: row["items"][1]["count"].update(value=3)),
        ("dev-fr-01", lambda row: row["items"][0]["count"].update(unit="single")),
        ("dev-pt-01", lambda row: row["items"][0]["image"].update(index=1)),
        ("dev-de-01", lambda row: row["items"][0].update(text="einen Hund")),
        ("dev-de-01", lambda row: row.pop("items") and row.update(skip="unreadable")),
    ],
)
def test_a_disagreement_drops_the_row_and_lists_both_readings(
    tmp_path: Path, row_id: str, mutation: Any
) -> None:
    report = compared(tmp_path, lambda by_id: mutation(by_id[row_id]))
    assert dropped_ids(report) == [row_id]
    only = report["dropped"][0]
    assert only["reasons"] and only["first"] and only["langs"]
    assert report["agreed_rows"] == 83
    assert row_id not in report["scored_ids"]


def test_a_missing_second_reading_drops_the_row(tmp_path: Path) -> None:
    def remove(by_id: dict[str, Any]) -> None:
        by_id["dev-en-01"]["id"] = "dev-en-99"

    report = compared(tmp_path, remove)
    assert dropped_ids(report) == ["dev-en-01"]
    assert report["rows_without_second_reading"] == ["dev-en-01"]
    assert report["second_reading_ids_not_in_set"] == ["dev-en-99"]


def test_a_different_count_basis_is_a_soft_note_not_a_drop(tmp_path: Path) -> None:
    report = compared(
        tmp_path, lambda by_id: by_id["ho-en-01"]["items"][1]["count"].update(basis="total")
    )
    assert report["dropped_rows"] == 0
    assert [note["id"] for note in report["soft_notes"]] == ["ho-en-01"]


def test_a_different_span_granularity_is_not_a_disagreement(tmp_path: Path) -> None:
    """One labeller's count item may include the noun that the other labels as wanted."""

    report = compared(
        tmp_path, lambda by_id: by_id["dev-en-01"]["items"][0].update(text="a bowl, not a plate")
    )
    assert report["dropped_rows"] == 0


def test_a_wording_remark_of_the_second_labeller_is_listed(tmp_path: Path) -> None:
    report = compared(tmp_path, lambda by_id: by_id["ho-tr-04"].update(wording="reads unnaturally"))
    assert report["wording_remarks"] == [{"id": "ho-tr-04", "wording": "reads unnaturally"}]


def test_the_checked_in_second_labels_carry_no_wording_remark_and_no_skip() -> None:
    assert not any("wording" in row or "skip" in row for row in second_rows())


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

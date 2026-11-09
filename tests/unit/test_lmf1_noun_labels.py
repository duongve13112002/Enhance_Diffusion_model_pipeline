"""Decision 637: explicit gold nouns, exact binding, and prior frozen-label parity."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import unicodedata
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

SET = Path(__file__).resolve().parents[1] / "fixtures/lmf1"
WIDENED = {"dev-ja-01", "ho-ja-01", "ho-ko-01", "ho-th-01"}


def load(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(f"noun_labels_{name}", SET / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def semantic_bytes(rows: list[dict[str, Any]]) -> bytes:
    """Retain every old label except the four approved count excerpt geometries."""
    rows = json.loads(json.dumps(rows))
    for row in rows:
        widened_primary = row["id"] in WIDENED and row.get("split") in ("dev", "heldout")
        if widened_primary:
            row.pop("item_spans", None)
        for item in row["items"]:
            if "count" in item:
                item["count"].pop("noun_quote", None)
                if widened_primary:
                    for key in ("text", "start", "end"):
                        item.pop(key, None)
    return json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


@pytest.mark.parametrize(
    "name", ("dev.jsonl", "heldout.jsonl", "second_labels_gemini.jsonl", "construction.jsonl")
)
def test_previous_frozen_count_values_and_verdicts_are_unchanged(name: str) -> None:
    previous = json.loads((SET / "decision637_previous.json").read_bytes())["files"][name]
    raw = (SET / name).read_bytes()
    rows = load("compare_labels")._read_jsonl(raw)
    assert len(rows) == previous["rows"]
    assert sum("count" in item for row in rows for item in row["items"]) == previous["count_slots"]
    assert hashlib.sha256(semantic_bytes(rows)).hexdigest() == previous["semantic_sha256"]
    if name == "construction.jsonl":
        assert hashlib.sha256(raw).hexdigest() == previous["previous_sha256"]
    if name == "second_labels_gemini.jsonl":
        assert raw.startswith(b"\xef\xbb\xbf")


def test_all_primary_nouns_bind_inside_their_excerpts() -> None:
    comparator = load("compare_labels")
    slots = 0
    for name in ("dev.jsonl", "heldout.jsonl"):
        for row in comparator._read_jsonl((SET / name).read_bytes()):
            for item in row["items"]:
                if "count" not in item:
                    continue
                quote = item["count"]["noun_quote"]
                assert comparator.noun_quote(row["prompt"], quote)
                assert (
                    unicodedata.normalize("NFC", item["text"]).count(
                        unicodedata.normalize("NFC", quote)
                    )
                    == 1
                )
                slots += 1
    assert slots == 34


@pytest.mark.parametrize("side", ("first", "second"))
@pytest.mark.parametrize("quote", (None, "", 2, "cafe", "cafés cafés", "ca\u200bfés"))
def test_comparison_refuses_missing_or_inexact_nouns(tmp_path: Path, side: str, quote: Any) -> None:
    report = compare_synthetic(tmp_path, side, quote)
    assert report["scored_ids"] == []
    assert report["dropped_rows"] == 1


def compare_synthetic(tmp_path: Path, side: str, quote: Any, prompt: str = "2 cafés") -> Any:
    item: dict[str, Any] = {
        "role": "count",
        "text": prompt,
        "start": 0,
        "end": len(prompt),
        "count": {"value": 2, "unit": "single", "basis": "total", "noun_quote": "cafés"},
    }
    first: dict[str, Any] = {"id": "synthetic", "langs": ["fr"], "prompt": prompt, "items": [item]}
    second = json.loads(json.dumps(first))
    target = first if side == "first" else second
    if quote is None:
        del target["items"][0]["count"]["noun_quote"]
    else:
        target["items"][0]["count"]["noun_quote"] = quote
    for name, rows in (
        ("dev.jsonl", [first]),
        ("heldout.jsonl", []),
        ("second_labels_gemini.jsonl", [second]),
    ):
        (tmp_path / name).write_bytes(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode()
        )
    return json.loads(load("compare_labels").compare(tmp_path))


def test_comparison_accepts_exact_nfc_equivalence(tmp_path: Path) -> None:
    report = compare_synthetic(tmp_path, "second", "cafe\u0301s")
    assert report["agreed_rows"] == 1


def test_comparison_refuses_repeated_nouns_even_when_readers_agree(tmp_path: Path) -> None:
    report = compare_synthetic(tmp_path, "second", "cafés", "2 cafés et cafés")
    assert report["dropped_rows"] == 1


def test_overlapping_occurrences_are_ambiguous() -> None:
    with pytest.raises(ValueError, match="occurs 2 times"):
        load("compare_labels").noun_quote("aaa", "aa")


def test_comparison_refuses_a_different_unique_noun(tmp_path: Path) -> None:
    report = compare_synthetic(tmp_path, "second", "vélos", "2 cafés et vélos")
    assert report["dropped_rows"] == 1


def test_comparison_binds_nouns_to_counts_instead_of_comparing_a_noun_bag(tmp_path: Path) -> None:
    compare_synthetic(tmp_path, "second", "cafés", "2 cafés et 3 vélos")
    for name in ("dev.jsonl", "second_labels_gemini.jsonl"):
        rows = json.loads((tmp_path / name).read_bytes())
        extra = json.loads(json.dumps(rows["items"][0]))
        extra["count"].update(value=3, noun_quote="vélos")
        rows["items"].append(extra)
        if name.startswith("second"):
            rows["items"][0]["count"]["noun_quote"] = "vélos"
            rows["items"][1]["count"]["noun_quote"] = "cafés"
        (tmp_path / name).write_bytes((json.dumps(rows) + "\n").encode())
    assert json.loads(load("compare_labels").compare(tmp_path))["dropped_rows"] == 1


@given(st.text(min_size=1))
def test_noun_binding_accepts_any_unique_exact_nfc_quote(text: str) -> None:
    comparator = load("compare_labels")
    assert comparator.noun_quote(text, unicodedata.normalize("NFD", text)) == unicodedata.normalize(
        "NFC", text
    )


def test_generator_reproduces_labels_without_noun_inference() -> None:
    generator = load("build_lmf1")
    files = generator.build()
    for name in ("dev.jsonl", "heldout.jsonl", "construction.jsonl"):
        assert files[name] == (SET / name).read_bytes()


def test_only_the_four_approved_primary_excerpts_widen() -> None:
    expected = {
        "dev-ja-01": ("車を一台", 0, 4),
        "ho-ja-01": ("鳥を三羽", 17, 21),
        "ho-ko-01": ("새 두세 마리", 20, 27),
        "ho-th-01": ("นกสามตัว", 30, 38),
        "ho-es-01": ("dos pares de zapatos", 30, 50),
    }
    comparator = load("compare_labels")
    for name in ("dev.jsonl", "heldout.jsonl"):
        for row in comparator._read_jsonl((SET / name).read_bytes()):
            if row["id"] in expected:
                item = next(item for item in row["items"] if "count" in item)
                assert (item["text"], item["start"], item["end"]) == expected.pop(row["id"])
    assert not expected


@pytest.mark.parametrize("noun", (None, "", "absent", "cafés cafés"))
def test_generator_refuses_missing_or_unbound_primary_nouns(noun: Any) -> None:
    generator = load("build_lmf1")
    raw: tuple[Any, ...] = ("C", "2 cafés", 2, "single", "2", "digit", "total", None)
    if noun is not None:
        raw = (*raw, noun)
    with pytest.raises(generator.LabelError):
        generator._row("dev", "synthetic", ("fr",), ("count",), "2 cafés", (raw,))


def test_generator_refuses_ambiguous_prompt_binding() -> None:
    generator = load("build_lmf1")
    raw = ("C", "2 cafés", 2, "single", "2", "digit", "total", None, "cafés")
    with pytest.raises(generator.LabelError):
        generator._row("dev", "synthetic", ("fr",), ("count",), "2 cafés et cafés", (raw,))


def test_generator_refuses_noun_outside_primary_excerpt() -> None:
    generator = load("build_lmf1")
    raw = ("C", "2 cafés", 2, "single", "2", "digit", "total", None, "vélos")
    with pytest.raises(generator.LabelError):
        generator._row("dev", "synthetic", ("fr",), ("count",), "2 cafés et vélos", (raw,))


@pytest.mark.parametrize("side", ("first", "second"))
@pytest.mark.parametrize("quote", ("CAFÉS", "café\uff53"))
def test_nfc_binding_never_casefolds_or_applies_compatibility_folding(
    tmp_path: Path, side: str, quote: str
) -> None:
    report = compare_synthetic(tmp_path, side, quote)
    assert report["dropped_rows"] == 1
    assert report["scored_ids"] == []

"""The T-VL-EMBED pre-registered extension and N059 query blocks (CPU, no model).

Evidence class: ``unit``. These tests pin the coverage that review A F-1 and review B B-1 asked
for: every language, every language pair and a triple that holds each pair, at least
``language_min_queries`` confirm queries per cell, and independent no-match / near-miss queries
for the N059 gate. The committed split's confirm concepts are the 18 subject-bank keys.
"""

from __future__ import annotations

import itertools
from collections import Counter
from typing import Any

import pytest

from scripts.retrieval_eval import vl_embed_eval as ev
from scripts.retrieval_eval import vl_embed_extension as ex
from scripts.retrieval_eval.vl_embed_queries import QUERIES, QuerySetError, build_rows

CONFIRM = sorted(ex.SUBJECTS)
MINIMUM = 10


def _base() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = build_rows()
    for row in rows:
        row.update(block="base", kind="positive", cluster=None)
    return rows


def _all() -> list[dict[str, Any]]:
    base = _base()
    extension = ex.build_extension_rows(CONFIRM, len(base) + 1)
    negatives = ex.build_negative_rows(len(base) + len(extension) + 1)
    return [*base, *extension, *negatives]


def test_the_committed_tables_pass_their_own_validation() -> None:
    ex.validate_extension(_all(), confirm=CONFIRM, minimum=MINIMUM)


def test_the_triples_place_every_language_pair_in_a_triple() -> None:
    covered = {pair for triple in ex.TRIPLES for pair in itertools.combinations(triple, 2)}
    assert covered == set(ex.PAIRS)
    assert len(ex.PAIRS) == 28 and len(ex.LANGUAGES) == 8


def test_every_confirm_cell_holds_the_minimum_after_the_extension() -> None:
    rows = [row for row in _all() if row["kind"] == "positive" and row["concept_id"] in CONFIRM]
    counts: Counter[str] = Counter()
    for row in rows:
        for name in ex.slice_names(row):
            counts[name] += 1
    for name in ex.required_slices():
        assert counts[name] >= MINIMUM, name


def test_extension_rows_name_confirm_concepts_only_and_are_deterministic() -> None:
    first = ex.build_extension_rows(CONFIRM, 1000)
    again = ex.build_extension_rows(CONFIRM, 1000)
    assert first == again
    assert {row["concept_id"] for row in first} <= set(CONFIRM)
    assert [row["query_id"] for row in first] == sorted({row["query_id"] for row in first})
    cells = Counter("+".join(sorted(ex.row_languages(row))) for row in first)
    assert set(cells.values()) == {ex.CELL_QUERIES}
    with pytest.raises(QuerySetError):
        ex.build_extension_rows(CONFIRM[:-1], 1)


def test_negative_rows_have_no_gold_concept_and_independent_clusters() -> None:
    negatives = ex.build_negative_rows(1)
    kinds = Counter(str(row["kind"]) for row in negatives)
    assert kinds == {"no_match": ex.NO_MATCH, "near_miss": ex.NEAR_MISS}
    assert all(row["concept_id"] is None for row in negatives)
    clusters = [row["cluster"] for row in negatives]
    assert len(set(clusters)) == len(clusters)
    assert len({str(row["text"]) for row in negatives}) == len(negatives)
    languages = {ex.row_languages(row) for row in negatives}
    assert {frozenset({code}) for code in ex.LANGUAGES} <= languages


def test_validation_refuses_a_missing_required_cell_and_a_gold_negative() -> None:
    rows = _all()
    without_thai = [row for row in rows if row["language"] != "th" or row["block"] == "base"]
    with pytest.raises(QuerySetError):
        ex.validate_extension(without_thai, confirm=CONFIRM, minimum=MINIMUM)
    broken = [dict(row) for row in rows]
    first_negative = next(row for row in broken if row["kind"] != "positive")
    first_negative["concept_id"] = CONFIRM[0]
    with pytest.raises(QuerySetError, match="gold"):
        ex.validate_extension(broken, confirm=CONFIRM, minimum=MINIMUM)


def test_a_minimum_above_the_cell_size_is_refused() -> None:
    with pytest.raises(QuerySetError, match="fewer queries than language_min_queries"):
        ex.validate_extension(_all(), confirm=CONFIRM, minimum=ex.CELL_QUERIES + 1)


def test_validation_refuses_a_query_whose_script_does_not_match_its_language_tag() -> None:
    rows = [dict(row) for row in _all()]
    target = next(row for row in rows if row["block"] == "extension" and row["language"] == "fr")
    target["text"] = "日本語の問い合わせ"
    with pytest.raises(QuerySetError):
        ex.validate_extension(rows, confirm=CONFIRM, minimum=MINIMUM)


def test_slices_cover_languages_mixes_and_the_mixes_without_english_or_vietnamese() -> None:
    mixed = {"language": "mixed", "mix_family": "ja+ko+th"}
    assert ex.slice_names(mixed) == [
        "overall",
        "lang:mixed",
        "mixed",
        "mix_family:ja+ko+th",
        "mixed_without_vi",
        "mixed_without_en_vi",
        "other_languages",
    ]
    assert "mixed_with_vi" in ex.slice_names({"language": "mixed", "mix_family": "en+vi"})
    plain = ex.slice_names({"language": "vi_plain", "mix_family": None})
    assert "vietnamese" in plain and "lang:vi_plain" in plain
    assert "other_languages" not in plain
    assert "other_languages" in ex.slice_names({"language": "th", "mix_family": None})


def test_the_spec_names_each_added_commitment() -> None:
    text = ex.SPEC_TEXT_V2
    for phrase in ("production", "no-match", "near-miss", "language_min_queries"):
        assert phrase.lower() in text.lower(), phrase


# ---------------------------------------------------------------- plan_queries

SEED = 20261104
FIT_CONCEPTS = 9


def _corpus() -> dict[str, Any]:
    concepts = [
        {
            "concept_id": concept,
            "preferred_label": f"label of {concept[-4:]}",
            "labels": [],
            "description": None,
        }
        for concept in sorted(QUERIES)
    ]
    return {"concepts": concepts, "assets": [{"asset_id": "asset-zzz"}]}


def test_the_seeded_split_leaves_exactly_the_subject_bank_on_the_confirm_side() -> None:
    rows, split = ev.plan_queries(_corpus(), seed=SEED, fit_concepts=FIT_CONCEPTS)
    assert split["confirm"] == CONFIRM
    assert len(split["fit"]) == FIT_CONCEPTS
    counts = Counter(str(row["block"]) for row in rows)
    assert counts["base"] == len(build_rows())
    assert counts["extension"] > 0 and counts["n059"] == ex.NO_MATCH + ex.NEAR_MISS
    clusters = split["negative_clusters"]
    assert set(clusters["fit"]) | set(clusters["confirm"]) == {
        row["cluster"] for row in rows if row["kind"] != "positive"
    }
    assert not set(clusters["fit"]) & set(clusters["confirm"])
    assert clusters["fit"] and clusters["confirm"]


def test_the_plan_is_deterministic_and_the_sides_follow_concepts_and_clusters() -> None:
    first = ev.plan_queries(_corpus(), seed=SEED, fit_concepts=FIT_CONCEPTS)
    second = ev.plan_queries(_corpus(), seed=SEED, fit_concepts=FIT_CONCEPTS)
    assert first == second
    rows, split = first
    for row in rows:
        side = ev.row_side(row, split)
        if row["kind"] == "positive":
            assert (side == "fit") == (row["concept_id"] in split["fit"])
        else:
            assert (side == "fit") == (row["cluster"] in split["negative_clusters"]["fit"])


def test_a_split_that_does_not_match_the_subject_bank_is_refused() -> None:
    with pytest.raises(ev.EvaluationError, match="query set refused"):
        ev.plan_queries(_corpus(), seed=SEED + 1, fit_concepts=FIT_CONCEPTS)
    with pytest.raises(ev.EvaluationError, match="both sides"):
        ev.plan_queries(_corpus(), seed=SEED, fit_concepts=0)


def test_a_query_that_names_a_hash_or_a_file_is_refused() -> None:
    corpus = _corpus()
    named = str(ex.build_negative_rows(1)[0]["text"])
    corpus["assets"] = [{"asset_id": named}]
    with pytest.raises(ev.EvaluationError, match="query"):
        ev.plan_queries(corpus, seed=SEED, fit_concepts=FIT_CONCEPTS)


def test_the_protocol_freezes_the_scorer_the_slices_and_the_n059_numbers() -> None:
    parameters = ev.PROTOCOL_PARAMETERS
    assert parameters["scorer"] == "production_hybrid_v1"
    assert parameters["required_slices"] == ex.required_slices()
    assert parameters["extension_cell_queries"] == ex.CELL_QUERIES
    assert parameters["n059"] == {
        "false_accept_bound": 0.10,
        "min_no_match": 60,
        "min_near_miss": 20,
    }
    assert ev.FREEZE_KIND.endswith("-v2") and ev.REPORT_KIND.endswith("-v2")

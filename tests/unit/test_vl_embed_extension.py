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
from pydantic import ValidationError

from scripts.retrieval_eval import vl_embed_eval as ev
from scripts.retrieval_eval import vl_embed_extension as ex
from scripts.retrieval_eval.vl_embed_queries import QuerySetError
from tests.support.vl_embed_plan import DATA, PLAN, QUERIES, build_rows, changed_plan

CONFIRM = sorted({row["concept_id"] for row in DATA if row["block"] == "extension"})
PAIRS = tuple(tuple(cell.split("+")) for cell in PLAN.extension_cells if len(cell.split("+")) == 2)
TRIPLES = tuple(
    tuple(cell.split("+")) for cell in PLAN.extension_cells if len(cell.split("+")) == 3
)
LANGUAGES = tuple(code for code in PLAN.language_codes if code not in PLAN.language_aliases)
CELL_QUERIES = 10
MINIMUM = 10


def _base() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = build_rows()
    for row in rows:
        row.update(block="base", kind="positive", cluster=None)
    return rows


def _all() -> list[dict[str, Any]]:
    base = _base()
    extension = ex.build_extension_rows(CONFIRM, len(base) + 1, data=DATA)
    negatives = ex.build_negative_rows(len(base) + len(extension) + 1, data=DATA)
    return [*base, *extension, *negatives]


def test_the_committed_tables_pass_their_own_validation() -> None:
    ex.validate_extension(_all(), confirm=CONFIRM, minimum=MINIMUM, plan=PLAN)


def test_the_triples_place_every_language_pair_in_a_triple() -> None:
    covered = {pair for triple in TRIPLES for pair in itertools.combinations(triple, 2)}
    assert covered == set(PAIRS)
    assert len(PAIRS) == 28 and len(LANGUAGES) == 8


def test_every_confirm_cell_holds_the_minimum_after_the_extension() -> None:
    rows = [row for row in _all() if row["kind"] == "positive" and row["concept_id"] in CONFIRM]
    counts: Counter[str] = Counter()
    for row in rows:
        for name in ex.slice_names(row, plan=PLAN):
            counts[name] += 1
    for name in ex.required_slices(plan=PLAN):
        assert counts[name] >= MINIMUM, name


def test_extension_rows_name_confirm_concepts_only_and_are_deterministic() -> None:
    first = ex.build_extension_rows(CONFIRM, 1000, data=DATA)
    again = ex.build_extension_rows(CONFIRM, 1000, data=DATA)
    assert first == again
    assert {row["concept_id"] for row in first} <= set(CONFIRM)
    assert [row["query_id"] for row in first] == sorted({row["query_id"] for row in first})
    cells = Counter("+".join(sorted(ex.row_languages(row, plan=PLAN))) for row in first)
    assert set(cells.values()) == {CELL_QUERIES}
    with pytest.raises(QuerySetError):
        ex.build_extension_rows(CONFIRM[:-1], 1, data=DATA)


def test_negative_rows_have_no_gold_concept_and_independent_clusters() -> None:
    negatives = ex.build_negative_rows(1, data=DATA)
    kinds = Counter(str(row["kind"]) for row in negatives)
    assert kinds == {
        "no_match": PLAN.negative_counts["no_match"],
        "near_miss": PLAN.negative_counts["near_miss"],
    }
    assert all(row["concept_id"] is None for row in negatives)
    clusters = [row["cluster"] for row in negatives]
    assert len(set(clusters)) == len(clusters)
    assert len({str(row["text"]) for row in negatives}) == len(negatives)
    languages = {ex.row_languages(row, plan=PLAN) for row in negatives}
    assert {frozenset({code}) for code in LANGUAGES} <= languages


def test_validation_refuses_a_missing_required_cell_and_a_gold_negative() -> None:
    rows = _all()
    without_thai = [row for row in rows if row["language"] != "th" or row["block"] == "base"]
    with pytest.raises(QuerySetError):
        ex.validate_extension(without_thai, confirm=CONFIRM, minimum=MINIMUM, plan=PLAN)
    broken = [dict(row) for row in rows]
    first_negative = next(row for row in broken if row["kind"] != "positive")
    first_negative["concept_id"] = CONFIRM[0]
    with pytest.raises(QuerySetError, match="gold"):
        ex.validate_extension(broken, confirm=CONFIRM, minimum=MINIMUM, plan=PLAN)


def test_a_minimum_above_the_cell_size_is_refused() -> None:
    with pytest.raises(QuerySetError, match="fewer queries than language_min_queries"):
        ex.validate_extension(_all(), confirm=CONFIRM, minimum=CELL_QUERIES + 1, plan=PLAN)


def test_language_tags_are_unverified_metadata_not_charset_inference() -> None:
    rows = [dict(row) for row in _all()]
    target = next(row for row in rows if row["block"] == "extension" and row["language"] == "fr")
    target["text"] = "日本語の問い合わせ"
    ex.validate_extension(rows, confirm=CONFIRM, minimum=MINIMUM, plan=PLAN)


def test_slices_cover_languages_mixes_and_the_mixes_without_english_or_vietnamese() -> None:
    mixed = {"language": "mixed", "mix_family": "ja+ko+th"}
    assert ex.slice_names(mixed, plan=PLAN) == [
        "overall",
        "lang:mixed",
        "mixed",
        "mix_family:ja+ko+th",
        "mixed_without_vi",
        "mixed_without_en_vi",
        "other_languages",
    ]
    assert "mixed_with_vi" in ex.slice_names(
        {"language": "mixed", "mix_family": "en+vi"}, plan=PLAN
    )
    plain = ex.slice_names({"language": "vi_plain", "mix_family": None}, plan=PLAN)
    assert "vietnamese" in plain and "lang:vi_plain" in plain
    assert "other_languages" not in plain
    assert "other_languages" in ex.slice_names({"language": "th", "mix_family": None}, plan=PLAN)


def test_the_spec_names_each_added_commitment() -> None:
    text = PLAN.spec_text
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
    rows, split = ev.plan_queries(
        _corpus(), plan=changed_plan(seed=SEED, fit_concepts=FIT_CONCEPTS), data=DATA
    )
    assert split["confirm"] == CONFIRM
    assert len(split["fit"]) == FIT_CONCEPTS
    counts = Counter(str(row["block"]) for row in rows)
    assert counts["base"] == len(build_rows())
    assert (
        counts["extension"] > 0
        and counts["n059"] == PLAN.negative_counts["no_match"] + PLAN.negative_counts["near_miss"]
    )
    clusters = split["negative_clusters"]
    assert set(clusters["fit"]) | set(clusters["confirm"]) == {
        row["cluster"] for row in rows if row["kind"] != "positive"
    }
    assert not set(clusters["fit"]) & set(clusters["confirm"])
    assert clusters["fit"] and clusters["confirm"]


def test_the_plan_is_deterministic_and_the_sides_follow_concepts_and_clusters() -> None:
    first = ev.plan_queries(
        _corpus(), plan=changed_plan(seed=SEED, fit_concepts=FIT_CONCEPTS), data=DATA
    )
    second = ev.plan_queries(
        _corpus(), plan=changed_plan(seed=SEED, fit_concepts=FIT_CONCEPTS), data=DATA
    )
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
        ev.plan_queries(
            _corpus(), plan=changed_plan(seed=SEED + 1, fit_concepts=FIT_CONCEPTS), data=DATA
        )
    with pytest.raises(ValidationError):
        ev.plan_queries(_corpus(), plan=changed_plan(seed=SEED, fit_concepts=0), data=DATA)


def test_a_query_that_names_a_hash_or_a_file_is_refused() -> None:
    corpus = _corpus()
    named = str(ex.build_negative_rows(1, data=DATA)[0]["text"])
    corpus["assets"] = [{"asset_id": named}]
    with pytest.raises(ev.EvaluationError, match="query"):
        ev.plan_queries(corpus, plan=changed_plan(seed=SEED, fit_concepts=FIT_CONCEPTS), data=DATA)


def test_the_protocol_freezes_the_scorer_the_slices_and_the_n059_numbers() -> None:
    parameters = PLAN.model_dump(mode="json")
    assert parameters["scorer"] == "production_hybrid_v1"
    assert parameters["required_slices"] == ex.required_slices(plan=PLAN)
    assert set(parameters["extension_cells"].values()) == {CELL_QUERIES}
    assert parameters["n059"] == {
        "false_accept_bound": 0.10,
        "min_no_match": 60,
        "min_near_miss": 20,
    }
    assert ev.FREEZE_KIND.endswith("-v3") and ev.REPORT_KIND.endswith("-v3")

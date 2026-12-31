"""Opaque model queries over exact/legacy snapshot columns; no prompt folding (R-261)."""

from __future__ import annotations

import asyncio
import time
import unicodedata
from pathlib import Path

import pytest
from pydantic import ValidationError

from image_correction.knowledge_text_projection import (
    MAX_LEXICAL_COLUMN_WEIGHT,
    MIN_LEXICAL_COLUMN_WEIGHT,
    fold_lexical_text,
)
from image_correction.reference_retrieval import (
    HybridReferenceRetriever,
    HybridRetrievalError,
    HybridRetrievalSettings,
    ScoredQueryResult,
    build_retrieval_snapshot,
    lexical_match_expression,
)
from tests.unit.test_reference_retrieval import RecordGateEvaluator, record, retrieval_settings

FOLDED = {
    "lexical_form": "exact_folded_unicode_v2",
    "lexical_column_weights": {"exact": 2.0, "folded": 1.0},
}
VECTOR = (1.0, 0.0, 0.0)


def _settings(root: Path, **overrides: object) -> HybridRetrievalSettings:
    return retrieval_settings(root, **(FOLDED | overrides))


def _retriever(
    settings: HybridRetrievalSettings, texts: dict[str, str]
) -> HybridReferenceRetriever:
    snapshot = build_retrieval_snapshot(
        settings, tuple(record(record_id, text, VECTOR) for record_id, text in texts.items())
    )
    retriever = HybridReferenceRetriever(settings, RecordGateEvaluator())
    retriever.activate(snapshot)
    return retriever


def _scores(retriever: HybridReferenceRetriever, query: str) -> ScoredQueryResult:
    return asyncio.run(
        retriever.score_records_async(query, VECTOR, deadline_monotonic=time.monotonic() + 30.0)
    )


def _hits(retriever: HybridReferenceRetriever, query: str) -> list[str]:
    """Matched record ids, best lexical rank first."""

    scored = [item for item in _scores(retriever, query).records if item.lexical_score > 0.0]
    return [item.record.record_id for item in sorted(scored, key=lambda i: -i.lexical_score)]


def test_exact_accent_match_ranks_first_even_against_the_id_tiebreak(project_tmp: Path) -> None:
    # Equal vectors: without the exact column "a-other-accent" would win on record id.
    retriever = _retriever(
        _settings(project_tmp), {"a-other-accent": "phở bó", "b-exact": "phở bò", "c-none": "cơm"}
    )
    result = _scores(retriever, "bò")
    assert [item.record.record_id for item in result.records][:2] == ["b-exact", "a-other-accent"]
    scores = {item.record.record_id: item.lexical_score for item in result.records}
    assert scores["b-exact"] > scores["a-other-accent"] == scores["c-none"] == 0.0
    assert _hits(retriever, "bo") != []  # the unaccented query finds both by folding
    assert sorted(_hits(retriever, "bo")) == ["a-other-accent", "b-exact"]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("dong", ["hau-dong"]),
        ("Đồng", ["hau-dong"]),
        ("ĐỒNG", ["hau-dong"]),
        ("hau dong", ["hau-dong"]),
        ("banh bot loc", ["banh"]),
        ("đinh", []),  # The model field is never folded to bind another spelling.
    ],
)
def test_d_with_stroke_and_stacked_marks_fold(
    project_tmp: Path, query: str, expected: list[str]
) -> None:
    # SQLite's remove_diacritics 2 never folds U+0111 (no decomposition); the shadow column does.
    assert fold_lexical_text("Đồng đỏ") == "dong do"
    retriever = _retriever(
        _settings(project_tmp),
        {"banh": "Bánh bột lọc", "dinh-plain": "dinh lang", "hau-dong": "Hầu đồng"},
    )
    assert _hits(retriever, query) == expected


def test_nfd_query_scores_like_its_nfc_form(project_tmp: Path) -> None:
    retriever = _retriever(_settings(project_tmp), {"x": "Hầu đồng", "y": "hầu bao"})
    nfc = _scores(retriever, "Hầu đồng")
    nfd = _scores(retriever, unicodedata.normalize("NFD", "Hầu đồng"))
    assert nfd == nfc


@pytest.mark.parametrize("form", [FOLDED, {}])
@pytest.mark.parametrize(
    "query",
    [
        "bò NOT phở",
        "searchable_text: bò",
        "{searchable_folded} : bò",
        'bò" OR "phở',
        "bò* NEAR(phở)",
        "^bò + phở",
    ],
)
def test_fts_operators_in_a_query_are_serialized_as_one_literal_phrase(
    project_tmp: Path, form: dict[str, object], query: str
) -> None:
    retriever = _retriever(
        retrieval_settings(project_tmp, **form),
        {"a": "phở bò", "b": "not near or", "c": "searchable text"},
    )
    expression = lexical_match_expression(query, str(form.get("lexical_form", "unicode61_v1")))
    assert expression is not None
    assert '"' + query.replace('"', '""') + '"' in expression
    assert _hits(retriever, query) == []


@pytest.mark.parametrize("query", ["", "   ", "!!! ... ---", "___", "́̀"])
def test_opaque_punctuation_is_not_classified_by_word_shape(project_tmp: Path, query: str) -> None:
    expression = lexical_match_expression(query, "exact_folded_unicode_v2")
    assert (expression is None) == (not query.strip())
    retriever = _retriever(_settings(project_tmp), {"a": "phở bò"})
    assert _hits(retriever, query) == []


def test_match_expression_preserves_the_complete_model_field() -> None:
    assert lexical_match_expression("Phở BÒ phở", "unicode61_v1") == '"Phở BÒ phở"'
    assert lexical_match_expression("Phở BÒ pho", "exact_folded_unicode_v2") == (
        '{searchable_text searchable_folded} : ("Phở BÒ pho")'
    )


def test_ties_are_deterministic_by_record_id(project_tmp: Path) -> None:
    texts = {f"r{index}": "phở bò" for index in (3, 1, 2)}
    first = _scores(_retriever(_settings(project_tmp), texts), "pho")
    assert [item.record.record_id for item in first.records] == ["r1", "r2", "r3"]


def test_the_bounds_of_the_weight_range_are_accepted(project_tmp: Path) -> None:
    weights = {"exact": MAX_LEXICAL_COLUMN_WEIGHT, "folded": MIN_LEXICAL_COLUMN_WEIGHT}
    assert _settings(project_tmp, lexical_column_weights=weights).lexical_column_weights == weights


def test_column_weights_reach_the_ranking(project_tmp: Path) -> None:
    # Rows of equal length: "x" repeats the folded word, only "y" holds it exactly. A heavier
    # folded weight favours the repetition, a heavier exact weight the exact spelling. FTS5
    # weights the frequency inside bm25's saturation, so very large weights saturate both rows;
    # the filler rows keep the idf positive. Probe evidence:
    # tasks/archive/closed-20261231/R3_KB_IMPORT_TASK.md.
    texts = {"x": "bò " * 6, "y": "bo" + " cơm" * 5} | {f"z{index}": "cơm" for index in range(4)}
    folded_heavy = _settings(project_tmp, lexical_column_weights={"exact": 0.01, "folded": 1.0})
    assert _hits(_retriever(folded_heavy, texts), "bo") == ["x", "y"]
    exact_heavy = _settings(project_tmp, lexical_column_weights={"exact": 1.0, "folded": 0.01})
    assert _hits(_retriever(exact_heavy, texts), "bo") == ["y", "x"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"lexical_column_weights": {"exact": 1.0}},
        {"lexical_column_weights": {"folded": 1.0}},
        {"lexical_column_weights": {"exact": 1.0, "folded": 0.0}},
        {"lexical_column_weights": {"exact": -1.0, "folded": 1.0}},
        {"lexical_column_weights": {"exact": float("inf"), "folded": 1.0}},
        {"lexical_column_weights": {"exact": float("nan"), "folded": 1.0}},
        # F6: bm25 saturates (1e308 overflows) above the range, underflows (1e-300) below it.
        {"lexical_column_weights": {"exact": 1e308, "folded": 1.0}},
        {"lexical_column_weights": {"exact": 100.001, "folded": 1.0}},
        {"lexical_column_weights": {"exact": 1.0, "folded": 1e-300}},
        {"lexical_column_weights": {"exact": 1.0, "folded": 0.0099}},
        {"lexical_column_weights": {"exact": 1.0, "folded": 1.0, "title": 1.0}},
        {"lexical_column_weights": {"exact": "1.0", "folded": 1.0}},
        {"lexical_column_weights": None},
        {"lexical_form": "unicode61_v2"},
        {"lexical_form": None},
    ],
)
def test_invalid_lexical_form_or_weights_are_refused(
    project_tmp: Path, overrides: dict[str, object]
) -> None:
    with pytest.raises(ValidationError):
        _settings(project_tmp, **overrides)
    with pytest.raises(ValidationError):
        retrieval_settings(project_tmp, lexical_column_weights={"exact": 1.0, "folded": 1.0})


def test_a_snapshot_is_refused_under_another_lexical_form(project_tmp: Path) -> None:
    folded = _settings(project_tmp)
    snapshot = build_retrieval_snapshot(folded, (record("a", "phở bò", VECTOR),))
    retriever = HybridReferenceRetriever(retrieval_settings(project_tmp), RecordGateEvaluator())
    with pytest.raises(HybridRetrievalError, match="lexical form"):
        retriever.activate(snapshot)


def test_a_snapshot_is_refused_under_another_rights_class_map(project_tmp: Path) -> None:
    snapshot = build_retrieval_snapshot(_settings(project_tmp), (record("a", "phở bò", VECTOR),))
    other = _settings(project_tmp, rights_class_uses={"rnd_noncommercial": ["text_index"]})
    with pytest.raises(HybridRetrievalError, match="rights-class uses"):
        HybridReferenceRetriever(other, RecordGateEvaluator()).activate(snapshot)

"""Evaluation metrics of the concept-retrieval tooling (R3-CONCEPT-RETRIEVAL; R-258, R-261)."""

from __future__ import annotations

import math
import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from scripts.retrieval_eval.metrics import (
    binomial_cdf,
    clopper_pearson_lower,
    clopper_pearson_upper,
    concept_clusters,
    jaccard,
    latency_summary,
    leak_matches,
    nearest_rank,
    rank_metrics,
    rate_with_bounds,
    split_by_cluster,
    word_ngrams,
)
from scripts.retrieval_eval.store import Concept, Query


def test_zero_event_upper_bound_matches_the_closed_form() -> None:
    # With no events the bound solves (1 - p)^n = 1 - confidence exactly.
    assert clopper_pearson_upper(0, 59, 0.95) == pytest.approx(0.0495076, abs=1e-6)
    assert clopper_pearson_lower(59, 59, 0.95) == pytest.approx(0.9504924, abs=1e-6)


@given(st.integers(min_value=1, max_value=2000))
def test_zero_event_upper_bound_oracle(trials: int) -> None:
    expected = 1.0 - 0.05 ** (1.0 / trials)
    assert clopper_pearson_upper(0, trials, 0.95) == pytest.approx(expected, abs=1e-9)


def test_one_false_accept_needs_93_trials_for_a_five_percent_bound() -> None:
    assert clopper_pearson_upper(1, 60, 0.95) == pytest.approx(0.0766, abs=5e-4)
    assert clopper_pearson_upper(1, 100, 0.95) == pytest.approx(0.0466, abs=5e-4)
    assert clopper_pearson_upper(1, 93, 0.95) <= 0.05 < clopper_pearson_upper(1, 92, 0.95)


@given(
    st.integers(min_value=1, max_value=1500).flatmap(
        lambda n: st.tuples(st.just(n), st.integers(min_value=0, max_value=n))
    ),
    st.sampled_from([0.8, 0.9, 0.95, 0.99]),
)
def test_bounds_bracket_the_rate_and_hit_the_tail(pair: tuple[int, int], confidence: float) -> None:
    trials, successes = pair
    upper = clopper_pearson_upper(successes, trials, confidence)
    lower = clopper_pearson_lower(successes, trials, confidence)
    assert 0.0 <= lower <= successes / trials <= upper <= 1.0
    assert math.isfinite(upper) and math.isfinite(lower)
    if successes < trials:
        assert binomial_cdf(successes, trials, upper) == pytest.approx(1 - confidence, abs=1e-9)


@pytest.mark.parametrize(
    ("successes", "trials", "confidence"),
    [
        (2, 1, 0.95),
        (-1, 3, 0.95),
        (1, 0, 0.95),
        (True, 3, 0.95),
        (1, 3, 1.0),
        (1, 3, 0),
        (1, 3, 0.0),
    ],
)
def test_bounds_refuse_invalid_inputs(successes: int, trials: int, confidence: float) -> None:
    with pytest.raises(ValueError):
        clopper_pearson_upper(successes, trials, confidence)


def test_empty_slice_reports_no_rate() -> None:
    assert rate_with_bounds(0, 0, 0.95)["rate"] is None
    filled = rate_with_bounds(1, 4, 0.95)
    assert filled["rate"] == 0.25 and filled["upper"] is not None


def test_rank_metrics_drop_optional_concepts_from_the_ranking() -> None:
    ranked = ["opt", "other", "gold_b", "gold_a"]
    metrics = rank_metrics(ranked, gold=("gold_a", "gold_b"), optional=("opt",), ks=(1, 2, 3))
    assert metrics["recall_at"] == {"1": 0.0, "2": 0.5, "3": 1.0}
    assert metrics["reciprocal_rank"] == 0.5
    assert rank_metrics(["x"], gold=("y",), optional=(), ks=(1,))["reciprocal_rank"] == 0.0
    with pytest.raises(ValueError):
        rank_metrics(ranked, gold=(), optional=(), ks=(1,))


def test_nearest_rank_and_latency_summary() -> None:
    assert nearest_rank([3.0, 1.0, 2.0, 4.0], 0.5) == 2.0
    assert nearest_rank([3.0, 1.0, 2.0, 4.0], 0.95) == 4.0
    assert latency_summary([]) == {"p50": None, "p95": None, "max": None}
    with pytest.raises(ValueError):
        nearest_rank([1.0], 0.0)


def test_leak_matches_fold_diacritics_case_and_normal_form() -> None:
    reference = ["Một bát Phở Bò nóng hổi"]
    generated = {
        "card:visual": [unicodedata.normalize("NFD", "mot bat PHO BO dac biet")],
        "card:other": ["a red bicycle"],
    }
    assert leak_matches(reference, generated, 3) == [
        {"source": "card:visual", "ngram": "bat pho bo"},
        {"source": "card:visual", "ngram": "mot bat pho"},
    ]
    assert leak_matches(reference, generated, 6) == []
    with pytest.raises(ValueError):
        word_ngrams("a b", 0)


def test_leak_matches_greek_across_normal_forms() -> None:
    reference = ["Ώρα ΜΑΪΟΥ"]
    generated = unicodedata.normalize("NFD", "ωρα Μαΐου")
    assert not unicodedata.is_normalized("NFC", generated)
    assert leak_matches(reference, {"greek": [generated]}, 2) == [
        {"source": "greek", "ngram": "ωρα μαιου"},
    ]


def test_leak_matches_recompose_hangul_and_preserve_distinct_bases() -> None:
    reference = ["한글 \N{FULLWIDTH LATIN CAPITAL LETTER A}"]
    generated = {"same": [unicodedata.normalize("NFD", "한글 a")], "different": ["한결 A"]}
    assert leak_matches(reference, generated, 2) == [{"source": "same", "ngram": "한글 a"}]


def test_jaccard_of_empty_sets_is_zero() -> None:
    assert jaccard([], []) == 0.0
    assert jaccard(["a", "b"], ["b", "c"]) == pytest.approx(1 / 3)


def _concept(concept_id: str, neighbour: str | None = None) -> Concept:
    return Concept(concept_id, concept_id, "d", "generic", neighbour, True)


def _query(query_id: str, gold: tuple[str, ...] = (), forbid: tuple[str, ...] = ()) -> Query:
    return Query(
        query_id, "t", "en", "s", "plain", "generate", gold, (), forbid, (), not gold, "test"
    )


def test_clusters_join_neighbours_and_co_named_concepts() -> None:
    concepts = [_concept("a"), _concept("b", "a"), _concept("c"), _concept("d"), _concept("e")]
    queries = [_query("q1", gold=("c",), forbid=("d",))]
    clusters = concept_clusters(concepts, queries)
    assert clusters == {"a": "a", "b": "a", "c": "c", "d": "c", "e": "e"}


_IDS = [f"c{index:02d}" for index in range(12)]


@st.composite
def _corpus(draw: st.DrawFn) -> tuple[list[Concept], list[Query]]:
    count = draw(st.integers(min_value=1, max_value=len(_IDS)))
    ids = _IDS[:count]
    concepts = []
    for index, concept_id in enumerate(ids):
        neighbour = draw(st.one_of(st.none(), st.sampled_from(ids[: index + 1])))
        concepts.append(_concept(concept_id, None if neighbour == concept_id else neighbour))
    queries = []
    for number in range(draw(st.integers(min_value=0, max_value=15))):
        named = draw(st.lists(st.sampled_from(ids), max_size=3, unique=True))
        split_at = draw(st.integers(min_value=0, max_value=len(named)))
        queries.append(
            _query(f"q{number}", gold=tuple(named[:split_at]), forbid=tuple(named[split_at:]))
        )
    return concepts, queries


@given(_corpus(), st.integers(min_value=0, max_value=2**32), st.floats(0.05, 0.95))
def test_split_never_puts_one_cluster_on_both_sides(
    corpus: tuple[list[Concept], list[Query]], seed: int, fraction: float
) -> None:
    concepts, queries = corpus
    split = split_by_cluster(concepts, queries, seed=seed, fit_fraction=fraction)
    clusters = concept_clusters(concepts, queries)
    assert set(split.concept_side) == {concept.concept_id for concept in concepts}
    assert set(split.query_side) == {query.query_id for query in queries}
    for concept_id, root in clusters.items():
        assert split.concept_side[concept_id] == split.concept_side[root]
    for query in queries:
        for concept_id in query.concept_ids():
            assert split.query_side[query.query_id] == split.concept_side[concept_id]
    assert split.fit_concepts + split.confirm_concepts == len(concepts)
    again = split_by_cluster(
        list(reversed(concepts)), list(reversed(queries)), seed=seed, fit_fraction=fraction
    )
    assert again == split


@pytest.mark.parametrize(("seed", "fraction"), [(True, 0.5), (1, 1.0), (1, 0.0), (1, 1)])
def test_split_refuses_invalid_parameters(seed: int, fraction: float) -> None:
    with pytest.raises(ValueError):
        split_by_cluster([_concept("a")], [], seed=seed, fit_fraction=fraction)

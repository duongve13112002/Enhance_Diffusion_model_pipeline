"""Pure evaluation metrics for concept retrieval (R3-CONCEPT-RETRIEVAL; R-258, R-261).

Clopper-Pearson bounds use the exact binomial tail in log space (``math.lgamma``):
``math.comb`` products overflow a float near n = 1,000. The split keeps every concept
cluster on one side (N059 step 4), so no concept is tuned on one side and confirmed on
the other.
"""

from __future__ import annotations

import math
import random
import re
import unicodedata
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass

from image_correction.concept_mentions import normalize_query, trigram_fold

from .store import Concept, Query

# Protocol-bound bisection stop: far below any reported precision.
_BISECTION_STEPS = 200
_WORD = re.compile(r"[^\W_]+")


def _check_counts(successes: int, trials: int) -> None:
    for name, value in (("successes", successes), ("trials", trials)):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{name} must be an integer")
    if trials < 1 or not 0 <= successes <= trials:
        raise ValueError("need 0 <= successes <= trials and trials >= 1")


def _check_confidence(confidence: float) -> None:
    if not isinstance(confidence, float) or not 0.0 < confidence < 1.0:
        raise ValueError("confidence must be a float in (0, 1)")


def binomial_cdf(successes: int, trials: int, probability: float) -> float:
    """P(X <= successes) for X ~ Binomial(trials, probability)."""

    _check_counts(successes, trials)
    if probability <= 0.0:
        return 1.0
    if probability >= 1.0:
        return 1.0 if successes >= trials else 0.0
    log_p = math.log(probability)
    log_q = math.log1p(-probability)
    terms = [
        math.lgamma(trials + 1)
        - math.lgamma(index + 1)
        - math.lgamma(trials - index + 1)
        + index * log_p
        + (trials - index) * log_q
        for index in range(successes + 1)
    ]
    largest = max(terms)
    return min(1.0, math.exp(largest) * sum(math.exp(term - largest) for term in terms))


def clopper_pearson_upper(successes: int, trials: int, confidence: float) -> float:
    """One-sided upper bound: the p at which P(X <= successes) = 1 - confidence."""

    _check_counts(successes, trials)
    _check_confidence(confidence)
    if successes == trials:
        return 1.0
    target = 1.0 - confidence
    low, high = successes / trials, 1.0
    for _ in range(_BISECTION_STEPS):
        middle = (low + high) / 2.0
        if binomial_cdf(successes, trials, middle) > target:
            low = middle
        else:
            high = middle
    return high


def clopper_pearson_lower(successes: int, trials: int, confidence: float) -> float:
    """One-sided lower bound, by symmetry with the upper bound of the failures."""

    _check_counts(successes, trials)
    _check_confidence(confidence)
    if successes == 0:
        return 0.0
    return 1.0 - clopper_pearson_upper(trials - successes, trials, confidence)


def rate_with_bounds(count: int, trials: int, confidence: float) -> dict[str, object]:
    """A rate with both one-sided bounds; an empty slice reports no rate."""

    if trials == 0:
        return {"count": 0, "trials": 0, "rate": None, "lower": None, "upper": None}
    return {
        "count": count,
        "trials": trials,
        "rate": count / trials,
        "lower": clopper_pearson_lower(count, trials, confidence),
        "upper": clopper_pearson_upper(count, trials, confidence),
    }


def rank_metrics(
    ranked: Sequence[str],
    gold: Collection[str],
    optional: Collection[str],
    ks: Sequence[int],
) -> dict[str, object]:
    """Recall at each k and the reciprocal rank; optional concepts leave the ranking."""

    if not gold:
        raise ValueError("rank metrics need at least one gold concept")
    scored = [concept for concept in ranked if concept not in optional]
    wanted = set(gold)
    recall = {str(k): len(wanted & set(scored[:k])) / len(wanted) for k in ks}
    reciprocal = next(
        (1.0 / position for position, concept in enumerate(scored, 1) if concept in wanted), 0.0
    )
    return {"recall_at": recall, "reciprocal_rank": reciprocal}


def nearest_rank(values: Sequence[float], quantile: float) -> float | None:
    """The nearest-rank percentile (the smallest value covering ``quantile`` of the data)."""

    if not values:
        return None
    if not 0.0 < quantile <= 1.0:
        raise ValueError("quantile must be in (0, 1]")
    ordered = sorted(values)
    return ordered[max(0, math.ceil(quantile * len(ordered)) - 1)]


def latency_summary(values: Sequence[float]) -> dict[str, float | None]:
    return {
        "p50": nearest_rank(values, 0.5),
        "p95": nearest_rank(values, 0.95),
        "max": max(values) if values else None,
    }


def folded_words(text: str) -> list[str]:
    """Words of the NFC, invisible-free, folded text, in order."""

    return _WORD.findall(trigram_fold(normalize_query(text).text))


def jaccard(left: Iterable[str], right: Iterable[str]) -> float:
    first, second = set(left), set(right)
    union = first | second
    return len(first & second) / len(union) if union else 0.0


def word_ngrams(text: str, size: int) -> set[tuple[str, ...]]:
    if isinstance(size, bool) or not isinstance(size, int) or size < 1:
        raise ValueError("the n-gram size must be a positive integer")
    decomposed = unicodedata.normalize("NFKD", text)
    unmarked = "".join(char for char in decomposed if not unicodedata.combining(char))
    words = _WORD.findall(unicodedata.normalize("NFC", unmarked.casefold()))
    return {tuple(words[index : index + size]) for index in range(len(words) - size + 1)}


def leak_matches(
    reference_texts: Iterable[str],
    generated: Mapping[str, Iterable[str]],
    size: int,
) -> list[dict[str, str]]:
    """Every reference word n-gram that appears in a generated field, sorted."""

    reference: set[tuple[str, ...]] = set()
    for text in reference_texts:
        reference |= word_ngrams(text, size)
    found = {
        (source, " ".join(gram))
        for source, texts in generated.items()
        for text in texts
        for gram in word_ngrams(text, size) & reference
    }
    return [{"source": source, "ngram": gram} for source, gram in sorted(found)]


class _UnionFind:
    def __init__(self, items: Iterable[str]) -> None:
        self._parent = {item: item for item in items}

    def find(self, item: str) -> str:
        root = item
        while self._parent[root] != root:
            root = self._parent[root]
        while self._parent[item] != root:
            self._parent[item], item = root, self._parent[item]
        return root

    def union(self, left: str, right: str) -> None:
        first, second = self.find(left), self.find(right)
        if first != second:
            # The smaller id is the representative, so clusters do not depend on order.
            low, high = sorted((first, second))
            self._parent[high] = low


def concept_clusters(concepts: Sequence[Concept], queries: Sequence[Query]) -> dict[str, str]:
    """Concept id -> cluster representative over ``neighbour_of`` and co-named concepts."""

    sets = _UnionFind(concept.concept_id for concept in concepts)
    for concept in concepts:
        if concept.neighbour_of is not None:
            sets.union(concept.concept_id, concept.neighbour_of)
    for query in queries:
        named = sorted(query.concept_ids())
        for other in named[1:]:
            sets.union(named[0], other)
    return {concept.concept_id: sets.find(concept.concept_id) for concept in concepts}


@dataclass(frozen=True)
class Split:
    query_side: dict[str, str]
    concept_side: dict[str, str]
    clusters: int
    largest_cluster: int
    fit_concepts: int
    confirm_concepts: int


def split_by_cluster(
    concepts: Sequence[Concept],
    queries: Sequence[Query],
    *,
    seed: int,
    fit_fraction: float,
) -> Split:
    """Seeded cluster split into ``fit`` and ``confirm``.

    Shuffled clusters fill ``fit`` until it holds ``fit_fraction`` of the concepts. A query
    that names concepts follows their (single) cluster; a query that names none is split
    per slice in the same proportion.
    """

    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("seed must be an integer")
    if not isinstance(fit_fraction, float) or not 0.0 < fit_fraction < 1.0:
        raise ValueError("fit_fraction must be a float in (0, 1)")
    representative = concept_clusters(concepts, queries)
    members: dict[str, list[str]] = {}
    for concept_id, root in representative.items():
        members.setdefault(root, []).append(concept_id)
    order = sorted(members)
    generator = random.Random(seed)
    generator.shuffle(order)
    target = fit_fraction * len(representative)
    concept_side: dict[str, str] = {}
    placed = 0
    for root in order:
        side = "fit" if placed < target else "confirm"
        placed += len(members[root]) if side == "fit" else 0
        for concept_id in members[root]:
            concept_side[concept_id] = side
    query_side: dict[str, str] = {}
    unnamed: dict[str, list[str]] = {}
    for query in queries:
        named = query.concept_ids()
        if named:
            query_side[query.query_id] = concept_side[min(named)]
        else:
            unnamed.setdefault(query.slice, []).append(query.query_id)
    for slice_name in sorted(unnamed):
        ids = sorted(unnamed[slice_name])
        generator.shuffle(ids)
        cut = round(fit_fraction * len(ids))
        for position, query_id in enumerate(ids):
            query_side[query_id] = "fit" if position < cut else "confirm"
    fit = sum(1 for side in concept_side.values() if side == "fit")
    return Split(
        query_side=query_side,
        concept_side=concept_side,
        clusters=len(members),
        largest_cluster=max((len(ids) for ids in members.values()), default=0),
        fit_concepts=fit,
        confirm_concepts=len(concept_side) - fit,
    )

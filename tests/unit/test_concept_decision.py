"""RRF fusion and the abstention rule (R3-CONCEPT-RETRIEVAL pre-mortem classes 3-4).

Reranker scores here are labelled test doubles, not model output.
"""

from __future__ import annotations

import dataclasses
import math
from pathlib import Path
from typing import Any, Literal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.concept_decision import (
    COMPETING_CONCEPT_MARGIN_TOO_LOW,
    CONCEPT_LIMIT_EXCEEDED,
    CONTAINED_MENTION_VETOED,
    DENSE_COSINE_BELOW_FLOOR,
    NEGATION_CHECK_NOT_PASSED,
    NEGATION_CHECKS,
    NO_CANDIDATES,
    NO_MENTIONS,
    RERANK_PROBABILITY_BELOW_FLOOR,
    RERANKER_UNAVAILABLE,
    SCORE_MISSING,
    AbstentionPolicy,
    ConceptDecision,
    NegationCheck,
    ScoredCandidate,
    ScoreIdentity,
    WindowEvidence,
    decide_concepts,
    rrf_fuse,
    score_identity_digest,
    vector_cache_path,
    window_evidence,
)
from image_correction.concept_mentions import (
    MentionPlan,
    MentionWindow,
    normalize_query,
    word_windows,
)

POLICY = AbstentionPolicy(
    min_dense_cosine=0.75,
    min_rerank_probability=0.6,
    min_rerank_margin=0.2,
    max_concepts_per_prompt=2,
)
_IDS = ("ao_dai", "ao_tu_than", "non_la", "pho_bo")


def _candidate(
    concept: str, probability: float | None, cosine: float | None = 0.9
) -> ScoredCandidate:
    return ScoredCandidate(concept, cosine, probability)


def _window(
    start: int,
    end: int,
    *candidates: ScoredCandidate,
    kind: str = "words",
    check: NegationCheck = "not_required",
) -> WindowEvidence:
    return WindowEvidence(start, end, kind, candidates, check)  # type: ignore[arg-type]


def _decide(*windows: WindowEvidence, policy: AbstentionPolicy = POLICY) -> ConceptDecision:
    return decide_concepts(windows, policy, reranker_available=True)


def _accepted(decision: ConceptDecision) -> list[str]:
    return [concept.concept_id for concept in decision.accepted]


# RRF fusion

channel_names = st.sampled_from(("dense", "exact_folded_vi_v1", "trigram_folded"))
rankings = st.dictionaries(
    channel_names,
    st.lists(st.sampled_from((*_IDS, "banh_bot_loc", "ho_guom")), unique=True, max_size=6),
    min_size=1,
)


def _weights(names: object) -> st.SearchStrategy[dict[str, float]]:
    return st.fixed_dictionaries(
        {name: st.floats(0.05, 5.0) for name in names}  # type: ignore[attr-defined]
    )


@st.composite
def fusion_inputs(draw: st.DrawFn) -> tuple[dict[str, list[str]], dict[str, float], int]:
    ranked = draw(rankings)
    return ranked, draw(_weights(sorted(ranked))), draw(st.integers(1, 100))


@given(fusion_inputs())
def test_rrf_matches_the_reciprocal_rank_formula(data: tuple[dict, dict, int]) -> None:
    ranked, weights, k = data
    expected: dict[str, float] = {}
    for channel in sorted(ranked):
        for rank, record in enumerate(ranked[channel], start=1):
            expected[record] = expected.get(record, 0.0) + weights[channel] / (k + rank)
    fused = rrf_fuse(ranked, k=k, channel_weights=weights)
    assert dict(fused) == expected
    assert list(fused) == sorted(fused, key=lambda item: (-item[1], item[0]))


@given(fusion_inputs())
def test_rrf_ignores_mapping_order(data: tuple[dict, dict, int]) -> None:
    ranked, weights, k = data
    reversed_rankings = dict(reversed(list(ranked.items())))
    reversed_weights = dict(reversed(list(weights.items())))
    assert rrf_fuse(reversed_rankings, k=k, channel_weights=reversed_weights) == rrf_fuse(
        ranked, k=k, channel_weights=weights
    )


@given(fusion_inputs(), st.data())
def test_rrf_promotion_never_lowers_a_score(
    data: tuple[dict, dict, int], draw: st.DataObject
) -> None:
    ranked, weights, k = data
    movable = [channel for channel in sorted(ranked) if len(ranked[channel]) > 1]
    if not movable:
        return
    channel = draw.draw(st.sampled_from(movable))
    position = draw.draw(st.integers(1, len(ranked[channel]) - 1))
    record = ranked[channel][position]
    promoted = dict(ranked)
    order = list(ranked[channel])
    order[position - 1], order[position] = order[position], order[position - 1]
    promoted[channel] = order
    before = dict(rrf_fuse(ranked, k=k, channel_weights=weights))[record]
    after = dict(rrf_fuse(promoted, k=k, channel_weights=weights))[record]
    assert after > before


def test_rrf_breaks_ties_by_id_and_accepts_an_empty_channel() -> None:
    fused = rrf_fuse(
        {"dense": ["b", "a"], "trigram_folded": ["a", "b"], "exact_folded_vi_v1": []},
        k=60,
        channel_weights={"dense": 1.0, "trigram_folded": 1.0, "exact_folded_vi_v1": 2.0},
    )
    assert [record for record, _ in fused] == ["a", "b"]
    assert fused[0][1] == fused[1][1]


@pytest.mark.parametrize(
    ("rankings_value", "k", "weights"),
    [
        ({"dense": ["a"]}, 0, {"dense": 1.0}),
        ({"dense": ["a"]}, True, {"dense": 1.0}),
        ({"dense": ["a"]}, 60.0, {"dense": 1.0}),
        ({"dense": ["a"]}, 60, {}),
        ({"dense": ["a"]}, 60, {"dense": 1.0, "trigram_folded": 1.0}),
        ({"dense": ["a"]}, 60, {"dense": 0.0}),
        ({"dense": ["a"]}, 60, {"dense": math.nan}),
        ({"dense": ["a"]}, 60, {"dense": math.inf}),
        ({"dense": ["a", "a"]}, 60, {"dense": 1.0}),
    ],
)
def test_rrf_refuses_invalid_input(rankings_value: dict, k: object, weights: dict) -> None:
    with pytest.raises(ValueError, match="rrf"):
        rrf_fuse(rankings_value, k=k, channel_weights=weights)  # type: ignore[arg-type]


# Abstention invariant against an independent oracle

probabilities = st.one_of(st.none(), st.floats(0.0, 1.0), st.sampled_from((0.0, 0.6, 0.8, 1.0)))
cosines = st.one_of(st.none(), st.floats(-1.0, 1.0), st.sampled_from((0.75, 0.9)))


@st.composite
def windows(draw: st.DrawFn) -> WindowEvidence:
    start = draw(st.integers(0, 12))
    end = start + draw(st.integers(1, 12))
    ids = draw(st.lists(st.sampled_from(_IDS), unique=True, max_size=4))
    candidates = tuple(ScoredCandidate(i, draw(cosines), draw(probabilities)) for i in ids)
    kind = draw(st.sampled_from(("words", "words", "characters", "whole")))
    check = "not_required" if kind == "whole" else draw(st.sampled_from(NEGATION_CHECKS))
    return WindowEvidence(start, end, kind, candidates, check)


policies = st.builds(
    AbstentionPolicy,
    min_dense_cosine=st.floats(-1.0, 1.0),
    min_rerank_probability=st.floats(0.0, 1.0),
    min_rerank_margin=st.floats(0.0, 1.0),
    max_concepts_per_prompt=st.integers(1, 4),
)


def _oracle_top(window: WindowEvidence) -> tuple[ScoredCandidate, float] | None:
    if not window.candidates or any(c.rerank_probability is None for c in window.candidates):
        return None
    ranked = sorted(window.candidates, key=lambda c: (-(c.rerank_probability or 0.0), c.concept_id))
    runner = ranked[1].rerank_probability if len(ranked) > 1 else 0.0
    return ranked[0], (ranked[0].rerank_probability or 0.0) - (runner or 0.0)


def _oracle_claims(window: WindowEvidence, policy: AbstentionPolicy) -> set[str]:
    top = _oracle_top(window)
    if top is None or (top[0].rerank_probability or 0.0) < policy.min_rerank_probability:
        return set()
    best = top[0].rerank_probability or 0.0
    return {
        c.concept_id
        for c in window.candidates
        if best - (c.rerank_probability or 0.0) < policy.min_rerank_margin
        or c.rerank_probability == best
    }


@given(st.lists(windows(), max_size=6), policies)
def test_every_accepted_concept_passes_every_gate(
    evidence: list[WindowEvidence], policy: AbstentionPolicy
) -> None:
    decision = decide_concepts(evidence, policy, reranker_available=True)
    assert (decision.no_concept_reason is None) == bool(decision.accepted)
    assert len(decision.accepted) <= policy.max_concepts_per_prompt
    assert len({concept.concept_id for concept in decision.accepted}) == len(decision.accepted)
    # Rule 6: an ambiguous window never claims; it accepts only after a passed check.
    words = [
        window
        for window in evidence
        if window.kind != "whole" and window.negation_check == "not_required"
    ]
    word_claims = any(_oracle_claims(word, policy) for word in words)

    def qualifies(window: WindowEvidence, concept_id: str, probability: float) -> bool:
        found = _oracle_top(window)
        if found is None or window.negation_check not in ("not_required", "passed"):
            return False
        top, margin = found
        gates = (
            top.concept_id == concept_id
            and top.rerank_probability == probability
            and probability >= policy.min_rerank_probability
            and top.raw_cosine is not None
            and top.raw_cosine >= policy.min_dense_cosine
            and margin > 0.0
            and margin >= policy.min_rerank_margin
        )
        if not gates:
            return False
        if window.kind == "whole":
            return not word_claims
        return not any(
            outer.start <= window.start
            and window.end <= outer.end
            and (outer.start, outer.end) != (window.start, window.end)
            and _oracle_claims(outer, policy) - {concept_id}
            for outer in words
        )

    for concept in decision.accepted:
        assert any(
            (window.start, window.end) == (concept.start, concept.end)
            and qualifies(window, concept.concept_id, concept.rerank_probability)
            for window in evidence
        )


@given(st.lists(windows(), max_size=6), policies, st.randoms(use_true_random=False))
def test_decision_is_independent_of_window_order(
    evidence: list[WindowEvidence], policy: AbstentionPolicy, random: object
) -> None:
    shuffled = list(evidence)
    random.shuffle(shuffled)  # type: ignore[attr-defined]
    assert decide_concepts(shuffled, policy, reranker_available=True) == decide_concepts(
        evidence, policy, reranker_available=True
    )


@given(st.lists(windows(), min_size=1, max_size=6), policies)
def test_repeated_mentions_merge_to_the_same_evidence(
    evidence: list[WindowEvidence], policy: AbstentionPolicy
) -> None:
    once = decide_concepts(evidence, policy, reranker_available=True)
    twice = decide_concepts(evidence + evidence, policy, reranker_available=True)
    assert twice.no_concept_reason == once.no_concept_reason
    assert [dataclasses.replace(c, window_count=0) for c in twice.accepted] == [
        dataclasses.replace(c, window_count=0) for c in once.accepted
    ]
    assert [c.window_count for c in twice.accepted] == [2 * c.window_count for c in once.accepted]


@given(st.lists(windows(), max_size=6), policies)
def test_no_reranker_never_accepts(
    evidence: list[WindowEvidence], policy: AbstentionPolicy
) -> None:
    assert decide_concepts(evidence, policy, reranker_available=False) == ConceptDecision(
        (), RERANKER_UNAVAILABLE, ()
    )


@given(st.floats(0.6, 1.0), st.floats(0.0, 0.19), st.booleans())
def test_a_lead_below_the_margin_never_accepts(top: float, gap: float, swap: bool) -> None:
    second = max(top - gap, 0.0)
    first, other = ("ao_dai", "ao_ngu_than") if not swap else ("ao_ngu_than", "ao_dai")
    decision = _decide(_window(0, 6, _candidate(first, top), _candidate(other, second)))
    assert decision.accepted == ()
    assert decision.no_concept_reason == COMPETING_CONCEPT_MARGIN_TOO_LOW


@given(st.floats(-1.0, 0.75, exclude_max=True), st.floats(0.6, 1.0))
def test_a_cosine_below_the_floor_never_accepts(cosine: float, probability: float) -> None:
    # Whatever the fused score put this concept first, the raw cosine still gates it (4.1).
    decision = _decide(_window(0, 6, _candidate("ao_dai", probability, cosine)))
    assert decision.no_concept_reason == DENSE_COSINE_BELOW_FLOOR


# Pre-mortem cases


def test_near_neighbour_without_margin_abstains() -> None:
    decision = _decide(_window(0, 6, _candidate("ao_dai", 0.92), _candidate("ao_ngu_than", 0.88)))
    assert decision.no_concept_reason == COMPETING_CONCEPT_MARGIN_TOO_LOW


def test_repeated_mention_keeps_the_best_evidence() -> None:
    decision = _decide(
        _window(0, 6, _candidate("pho_bo", 0.8, 0.8)),
        _window(20, 26, _candidate("pho_bo", 0.95, 0.85)),
    )
    [concept] = decision.accepted
    assert (concept.start, concept.rerank_probability, concept.window_count) == (20, 0.95, 2)


def test_containing_window_vetoes_a_sub_mention() -> None:
    inner = _window(0, 6, _candidate("ao_dai", 0.97))
    outer = _window(0, 14, _candidate("ao_tu_than", 0.9), _candidate("ao_dai", 0.4))
    decision = _decide(inner, outer)
    assert _accepted(decision) == ["ao_tu_than"]
    assert [(v.concept_id, v.reason) for v in decision.vetoed] == [
        ("ao_dai", CONTAINED_MENTION_VETOED)
    ]


def test_containing_window_vetoes_even_when_its_own_cosine_fails() -> None:
    inner = _window(0, 6, _candidate("ao_dai", 0.97))
    outer = _window(0, 14, _candidate("ao_tu_than", 0.9, 0.5))
    decision = _decide(inner, outer)
    assert decision.accepted == ()
    assert decision.no_concept_reason == CONTAINED_MENTION_VETOED


def test_containing_window_with_competing_concepts_vetoes() -> None:
    inner = _window(0, 6, _candidate("ao_dai", 0.97))
    outer = _window(0, 14, _candidate("ao_tu_than", 0.9), _candidate("ao_dai", 0.85))
    decision = _decide(inner, outer)
    assert decision.accepted == ()
    assert decision.no_concept_reason == COMPETING_CONCEPT_MARGIN_TOO_LOW
    assert [v.concept_id for v in decision.vetoed] == ["ao_dai"]


def test_containing_window_of_the_same_concept_or_below_floor_does_not_veto() -> None:
    inner = _window(5, 11, _candidate("ao_dai", 0.97))
    same = _window(0, 11, _candidate("ao_dai", 0.8))
    weak = _window(5, 20, _candidate("non_la", 0.3))
    assert _accepted(_decide(inner, same, weak)) == ["ao_dai"]


def test_whole_prompt_is_read_only_when_no_word_window_claims() -> None:
    whole = _window(0, 40, _candidate("pho_bo", 0.9), kind="whole")
    silent = _window(0, 4, _candidate("pho_bo", 0.2))
    assert _accepted(_decide(silent, whole)) == ["pho_bo"]
    claiming = _window(0, 4, _candidate("non_la", 0.9, 0.3))
    decision = _decide(claiming, whole)
    assert decision.accepted == ()
    assert decision.no_concept_reason == DENSE_COSINE_BELOW_FLOOR


def test_dense_and_reranker_accept_without_a_lexical_hit() -> None:
    fused = rrf_fuse(
        {"dense": ["pho_bo", "ao_dai"], "exact_folded_vi_v1": []},
        k=60,
        channel_weights={"dense": 1.0, "exact_folded_vi_v1": 1.0},
    )
    candidates = [_candidate(concept, 0.9 if concept == "pho_bo" else 0.1) for concept, _ in fused]
    assert _accepted(_decide(_window(0, 6, *candidates))) == ["pho_bo"]


def test_single_candidate_uses_a_zero_runner_up() -> None:
    decision = _decide(_window(0, 6, _candidate("non_la", 0.7)))
    assert [(c.concept_id, c.margin) for c in decision.accepted] == [("non_la", 0.7)]


def test_runner_up_below_the_cosine_floor_still_competes() -> None:
    decision = _decide(
        _window(0, 6, _candidate("ao_dai", 0.9), _candidate("ao_ngu_than", 0.85, 0.1))
    )
    assert decision.no_concept_reason == COMPETING_CONCEPT_MARGIN_TOO_LOW


def test_equal_probabilities_never_accept_even_with_zero_margin() -> None:
    policy = dataclasses.replace(POLICY, min_rerank_margin=0.0)
    decision = _decide(
        _window(0, 6, _candidate("ao_dai", 0.9), _candidate("non_la", 0.9)), policy=policy
    )
    assert decision.no_concept_reason == COMPETING_CONCEPT_MARGIN_TOO_LOW


@pytest.mark.parametrize(
    ("windows_value", "reason"),
    [
        ((), NO_MENTIONS),
        ((_window(0, 6),), NO_CANDIDATES),
        ((_window(0, 6, _candidate("ao_dai", 0.9), _candidate("non_la", None)),), SCORE_MISSING),
        ((_window(0, 6, _candidate("ao_dai", 0.9, None)),), SCORE_MISSING),
        ((_window(0, 6, _candidate("ao_dai", 0.5)),), RERANK_PROBABILITY_BELOW_FLOOR),
    ],
)
def test_no_concept_reasons(windows_value: tuple[WindowEvidence, ...], reason: str) -> None:
    assert _decide(*windows_value) == ConceptDecision((), reason, ())


def test_more_concepts_than_the_limit_refuses_all() -> None:
    evidence = [
        _window(10 * i, 10 * i + 5, _candidate(concept, 0.9)) for i, concept in enumerate(_IDS[:3])
    ]
    assert _decide(*evidence).no_concept_reason == CONCEPT_LIMIT_EXCEEDED
    relaxed = dataclasses.replace(POLICY, max_concepts_per_prompt=3)
    assert _accepted(_decide(*evidence, policy=relaxed)) == list(_IDS[:3])


@pytest.mark.parametrize(
    "overrides",
    [
        {"min_dense_cosine": 1.5},
        {"min_dense_cosine": math.nan},
        {"min_rerank_probability": -0.1},
        {"min_rerank_margin": math.inf},
        {"min_rerank_margin": True},
        {"max_concepts_per_prompt": 0},
        {"max_concepts_per_prompt": 2.0},
    ],
)
def test_invalid_policies_are_refused(overrides: dict[str, object]) -> None:
    with pytest.raises(ValueError, match=next(iter(overrides))):
        dataclasses.replace(POLICY, **overrides)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "build",
    [
        lambda: ScoredCandidate("", 0.9, 0.9),
        lambda: ScoredCandidate("a", 1.1, 0.9),
        lambda: ScoredCandidate("a", 0.9, math.nan),
        lambda: WindowEvidence(3, 3, "words", (), "not_required"),
        lambda: WindowEvidence(-1, 3, "words", (), "not_required"),
        lambda: WindowEvidence(0, 3, "sentence", (), "not_required"),  # type: ignore[arg-type]
        lambda: WindowEvidence(
            0, 3, "words", (_candidate("a", 0.9), _candidate("a", 0.8)), "not_required"
        ),
        lambda: WindowEvidence(0, 3, "words", (), "skipped"),  # type: ignore[arg-type]
        lambda: window_evidence(_unaccented_plan().ambiguous_windows[0], (), negation_check=None),
        lambda: window_evidence(
            _unaccented_plan().ambiguous_windows[0],
            (),
            negation_check="not_required",  # type: ignore[arg-type]
        ),
        lambda: window_evidence(
            _unaccented_plan("a dress without sleeves").windows[0], (), negation_check="not_run"
        ),
    ],
)
def test_invalid_evidence_is_refused(build: object) -> None:
    with pytest.raises(ValueError):
        build()  # type: ignore[operator]


def test_window_evidence_refuses_a_bare_span() -> None:
    with pytest.raises(TypeError):
        window_evidence((0, 3), (), negation_check=None)  # type: ignore[arg-type]


# Rule 6: a real negation written without accents ("khong co non la" = "no conical hat").

_UNACCENTED_NEGATION = "khong co non la"


def _unaccented_plan(prompt: str = _UNACCENTED_NEGATION) -> MentionPlan:
    return word_windows(
        normalize_query(prompt),
        max_words=4,
        max_unspaced_characters=6,
        max_windows=256,
        include_whole_prompt=True,
        uncovered_script_negation="keep_flagged",
        negation_scope="phrase_v1",
        unaccented_cue_spans="keep_flagged",
    )


def _hat_evidence(
    plan: MentionPlan, check: Literal["not_run", "passed", "failed"]
) -> list[WindowEvidence]:
    # Every window, plain or flagged, scores "non_la" high: only the gate may stop it.
    best = (_candidate("non_la", 0.98, 0.95), _candidate("pho_bo", 0.01, 0.2))
    plain = [window_evidence(window, best, negation_check=None) for window in plan.windows]
    flagged = [
        window_evidence(window, best, negation_check=check) for window in plan.ambiguous_windows
    ]
    return plain + flagged


def test_unaccented_negation_yields_only_flagged_windows() -> None:
    plan = _unaccented_plan()
    assert plan.windows == ()
    assert plan.ambiguous_windows
    assert all(window.negation_ambiguous for window in plan.ambiguous_windows)
    assert any(window.text == "non la" for window in plan.ambiguous_windows)


@pytest.mark.parametrize("check", ["not_run", "failed"])
def test_flagged_mention_without_a_passed_check_is_never_accepted(
    check: Literal["not_run", "failed"],
) -> None:
    decision = _decide(*_hat_evidence(_unaccented_plan(), check))
    assert decision.accepted == ()
    assert decision.no_concept_reason == NEGATION_CHECK_NOT_PASSED


def test_flagged_mention_with_a_passed_check_is_accepted() -> None:
    assert _accepted(_decide(*_hat_evidence(_unaccented_plan(), "passed"))) == ["non_la"]


def test_flagged_windows_never_silence_or_veto_plain_evidence() -> None:
    # A flagged window neither claims (so the whole prompt is still read) nor vetoes.
    whole = _window(0, 15, _candidate("pho_bo", 0.9), kind="whole")
    flagged = _window(0, 15, _candidate("non_la", 0.98), check="not_run")
    assert _accepted(_decide(whole, flagged)) == ["pho_bo"]
    inner = _window(9, 15, _candidate("ao_dai", 0.97))
    outer = _window(0, 15, _candidate("non_la", 0.98), _candidate("ao_dai", 0.1), check="not_run")
    assert _accepted(_decide(inner, outer)) == ["ao_dai"]


@given(st.lists(windows(), max_size=6), policies)
def test_flagged_windows_never_change_the_plain_decision(
    evidence: list[WindowEvidence], policy: AbstentionPolicy
) -> None:
    # Flagged spans may only add candidates: without a passed check, adding them changes no
    # accepted concept and no veto of the plain windows.
    plain = [window for window in evidence if not window.ambiguous]
    unchecked = [
        dataclasses.replace(window, negation_check="not_run")
        for window in evidence
        if window.ambiguous
    ]
    base = decide_concepts(plain, policy, reranker_available=True)
    mixed = decide_concepts(plain + unchecked, policy, reranker_available=True)
    assert mixed.accepted == base.accepted
    assert mixed.vetoed == base.vetoed


def test_decision_refuses_a_policy_of_the_wrong_type() -> None:
    wrong: Any = {"min_dense_cosine": 0.75}
    with pytest.raises(TypeError):
        decide_concepts([], wrong, reranker_available=True)


# Score identity

IDENTITY = ScoreIdentity(
    family="qwen3_embedding",
    model="Qwen/Qwen3-Embedding-0.6B",
    revision="0" * 40,
    dimensions=1024,
    input_kind="query",
    instruction_sha256="a" * 64,
    text_form="semantic_text_v4",
    dtype="float32",
    allow_tf32=False,
    max_length_tokens=512,
    device_kind="cpu",
)
_CHANGES = {
    "dtype": st.just("float16"),
    "allow_tf32": st.just(True),
    "max_length_tokens": st.integers(1, 32_768).filter(lambda value: value != 512),
    "device_kind": st.just("cuda"),
    "family": st.just("bge_m3"),
    "model": st.text(min_size=1).filter(lambda value: value != IDENTITY.model),
    "revision": st.just("1" * 40),
    "dimensions": st.integers(1, 4096).filter(lambda value: value != 1024),
    "input_kind": st.just("document"),
    "instruction_sha256": st.just("b" * 64),
    "text_form": st.just("semantic_text_v3"),
}


@given(
    st.sampled_from(sorted(_CHANGES)).flatmap(lambda name: st.tuples(st.just(name), _CHANGES[name]))
)
def test_any_identity_change_changes_the_digest(change: tuple[str, object]) -> None:
    name, value = change
    changed = dataclasses.replace(IDENTITY, **{name: value})
    assert score_identity_digest(changed) != score_identity_digest(IDENTITY)


def test_vector_cache_path_binds_identity_and_text(project_tmp: Path) -> None:
    path = vector_cache_path(project_tmp, IDENTITY, "phở bò")
    assert path.parent == project_tmp / score_identity_digest(IDENTITY)
    assert path.suffix == ".bin"
    assert path != vector_cache_path(project_tmp, IDENTITY, "pho bo")
    assert score_identity_digest(IDENTITY) == score_identity_digest(dataclasses.replace(IDENTITY))


@pytest.mark.parametrize(
    "overrides",
    [
        {"family": ""},
        {"dimensions": 0},
        {"dimensions": True},
        {"instruction_sha256": "A" * 64},
        {"dtype": ""},
        {"allow_tf32": 1},
        {"max_length_tokens": 0},
        {"device_kind": "mps"},
    ],
)
def test_invalid_identities_are_refused(overrides: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        dataclasses.replace(IDENTITY, **overrides)  # type: ignore[arg-type]


# R3-CONCEPT-SRC-FIX F4: the whole prompt is a fallback; F5: every flag of a window needs a check.


def test_accepted_flagged_window_hides_the_whole_prompt_fallback() -> None:
    flagged = _window(9, 15, _candidate("non_la", 0.95), check="passed")
    whole = _window(0, 15, _candidate("ao_dai", 0.9), kind="whole")
    assert _accepted(_decide(flagged, whole)) == ["non_la"]


@given(st.lists(windows(), max_size=6), policies)
def test_property_whole_prompt_never_adds_to_an_accepting_word_window(
    evidence: list[WindowEvidence], policy: AbstentionPolicy
) -> None:
    words = [window for window in evidence if window.kind != "whole"]
    wholes = [window for window in evidence if window.kind == "whole"]
    base = decide_concepts(words, policy, reranker_available=True)
    mixed = decide_concepts(words + wholes, policy, reranker_available=True)
    if base.accepted:
        assert mixed.accepted == base.accepted
        assert mixed.vetoed == base.vetoed


_FLAGS = st.sampled_from(((False, False), (True, False), (False, True), (True, True)))


@given(
    _FLAGS,
    st.sampled_from(("words", "characters", "whole")),
    st.sampled_from((None, "not_run", "passed", "failed")),
)
def test_property_a_flagged_mention_window_accepts_only_with_a_passed_check(
    flags: tuple[bool, bool], kind: str, check: str | None
) -> None:
    ambiguous, unverifiable = flags
    window = MentionWindow(
        0,
        6,
        "non la",
        "non la",
        kind,
        2,
        unverifiable,
        ambiguous,
    )
    flagged = ambiguous or unverifiable
    candidates = (_candidate("non_la", 0.95),)
    if flagged != (check is not None):
        with pytest.raises(ValueError):
            window_evidence(window, candidates, negation_check=check)
        return
    evidence = window_evidence(window, candidates, negation_check=check)
    assert bool(_decide(evidence).accepted) == (not flagged or check == "passed")


def test_unverifiable_script_window_is_never_accepted_without_a_passed_check() -> None:
    plan = word_windows(
        normalize_query("ao dai ชุดไทย"),
        max_words=4,
        max_unspaced_characters=6,
        max_windows=256,
        include_whole_prompt=True,
        uncovered_script_negation="keep_flagged",
        negation_scope="phrase_v1",
        unaccented_cue_spans="exclude",
    )
    flagged = [window for window in plan.windows if window.negation_unverifiable]
    assert {window.kind for window in flagged} >= {"words", "whole"}
    candidates = (_candidate("non_la", 0.95),)
    for window in flagged:
        with pytest.raises(ValueError):
            window_evidence(window, candidates, negation_check=None)
        for check in ("not_run", "failed"):
            evidence = window_evidence(window, candidates, negation_check=check)
            decision = _decide(evidence)
            assert decision.accepted == ()
            assert decision.no_concept_reason == NEGATION_CHECK_NOT_PASSED
        passed = window_evidence(window, candidates, negation_check="passed")
        assert _accepted(_decide(passed)) == ["non_la"]

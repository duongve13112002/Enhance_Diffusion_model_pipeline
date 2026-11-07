"""Window-stage rankings of the concept-retrieval evaluation (R3-CONCEPT-RETRIEVAL)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from scripts.retrieval_eval.window_stage import (
    DENSE,
    FUSED,
    LEXICAL,
    LEXICAL_INPUTS,
    WindowBest,
    WindowSettings,
    accept,
    check_channel_weights,
    lexical_texts,
    plan_windows,
    stage_rankings,
    window_texts,
)

SETTINGS = WindowSettings(
    max_words=2,
    max_unspaced_characters=2,
    max_windows=64,
    include_whole_prompt=True,
)
WEIGHTS = {DENSE: 1.0, LEXICAL: 1.0}


def scored(concept: str, cosine: float, lexical: float = 0.0) -> Any:
    return SimpleNamespace(
        record=SimpleNamespace(record_id=concept), raw_cosine=cosine, lexical_score=lexical
    )


def test_window_texts_cover_every_clause_of_every_script() -> None:
    thai = "ผ้าไหม"
    texts = window_texts(["phở bò, " + thai], SETTINGS)
    assert {"phở", "bò", "phở bò"} <= texts
    assert any(text and set(text) <= set(thai) for text in texts)


def test_a_negated_phrase_is_windowed_like_any_other_in_every_language() -> None:
    """The plan is negation-blind (decisions 576, 577): nothing is cut for a negation."""

    for prompt, expected in (
        ("phở gà, không có phở bò", {"phở gà", "phở bò", "không có"}),
        ("pho ga, khong co non la", {"pho ga", "non la", "khong co"}),
        ("a cat without a hat", {"a cat", "without a", "a hat"}),
        ("没有斗笠", {"没有", "斗笠"}),
    ):
        assert expected <= window_texts([prompt], SETTINGS), prompt


def test_window_best_keeps_the_maximum_and_only_lexical_matches() -> None:
    best = WindowBest.empty()
    best.add([scored("a", 0.2, 0.5), scored("b", 0.9)])
    best.add([scored("a", 0.7), scored("b", 0.1, 1.0)])
    assert best.cosine == {"a": 0.7, "b": 0.9}
    assert best.lexical == {"a": 0.5, "b": 1.0}
    best.add([scored("c", -0.4)])
    assert "c" in best.cosine and "c" not in best.lexical


def test_stage_rankings_cut_each_channel_then_fuse() -> None:
    best = WindowBest(
        {"a": 0.9, "b": 0.8, "c": 0.8, "d": 0.1}, {"d": 1.0, "c": 0.5, "a": 1.0 / 3.0}
    )
    rankings = stage_rankings(best, per_channel_limit=2, rrf_k=60, channel_weights=WEIGHTS)
    # Ties go by concept id; the cut happens before fusion.
    assert rankings[DENSE] == ["a", "b"]
    assert rankings[LEXICAL] == ["d", "c"]
    assert rankings[FUSED] == ["a", "d", "b", "c"]
    with pytest.raises(ValueError):
        stage_rankings(best, per_channel_limit=0, rrf_k=60, channel_weights=WEIGHTS)


def test_a_zero_weight_channel_is_left_out_of_fusion() -> None:
    best = WindowBest({"a": 0.9, "b": 0.8}, {"b": 1.0, "c": 0.5})
    rankings = stage_rankings(
        best, per_channel_limit=4, rrf_k=60, channel_weights={DENSE: 0.0, LEXICAL: 2.0}
    )
    # The channels themselves still rank; only fusion drops the zero-weight one.
    assert rankings[DENSE] == ["a", "b"]
    assert rankings[FUSED] == rankings[LEXICAL] == ["b", "c"]
    dense_only = stage_rankings(
        best, per_channel_limit=4, rrf_k=60, channel_weights={DENSE: 1.0, LEXICAL: 0}
    )
    assert dense_only[FUSED] == ["a", "b"]


@pytest.mark.parametrize(
    "weights",
    [
        {DENSE: 0.0, LEXICAL: 0.0},
        {DENSE: -0.1, LEXICAL: 1.0},
        {DENSE: float("nan"), LEXICAL: 1.0},
        {DENSE: float("inf"), LEXICAL: 1.0},
        {DENSE: True, LEXICAL: 1.0},
        {DENSE: "1", LEXICAL: 1.0},
        {DENSE: 1.0},
        {DENSE: 1.0, LEXICAL: 1.0, "rerank": 1.0},
    ],
)
def test_channel_weights_are_refused(weights: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        check_channel_weights(weights)
    with pytest.raises(ValueError):
        stage_rankings(WindowBest.empty(), per_channel_limit=1, rrf_k=60, channel_weights=weights)


def test_lexical_texts_read_windows_or_the_prompt_and_its_segments() -> None:
    plan = plan_windows("phở gà nóng, không có phở bò", SETTINGS)
    windows = lexical_texts(plan, "windows")
    assert windows == list(dict.fromkeys(window.text for window in plan.windows))
    # The whole prompt and every clause are read, whatever the clause says.
    assert lexical_texts(plan, "prompt_and_segments") == [
        "phở gà nóng, không có phở bò",
        "phở gà nóng",
        "không có phở bò",
    ]
    whole = plan_windows("phở gà nóng hổi", SETTINGS)
    # The whole prompt is also the only segment; it is scored once.
    assert lexical_texts(whole, "prompt_and_segments") == ["phở gà nóng hổi"]
    assert LEXICAL_INPUTS == ("windows", "prompt_and_segments")
    with pytest.raises(ValueError):
        lexical_texts(plan, "segments")  # type: ignore[arg-type]


def test_the_window_stage_names_no_negation_policy() -> None:
    import scripts.retrieval_eval.window_stage as stage

    assert not any("negation" in name.lower() or "flagged" in name for name in vars(stage))


def test_accept_takes_the_first_concept_at_or_above_the_floor() -> None:
    cosine = {"a": 0.74, "b": 0.75, "c": 0.9}
    assert accept(["a", "b", "c"], cosine, 0.75) == "b"
    assert accept(["a"], cosine, 0.75) is None
    assert accept([], cosine, 0.75) is None


windows_strategy = st.lists(
    st.lists(
        st.tuples(
            st.sampled_from("abcdef"),
            st.floats(-1.0, 1.0, allow_nan=False),
            st.sampled_from([0.0, 0.25, 0.5, 1.0]),
        ),
        max_size=6,
    ),
    max_size=5,
)


full_windows_strategy = st.lists(
    st.tuples(
        st.lists(st.floats(-1.0, 1.0, allow_nan=False), min_size=4, max_size=4),
        st.dictionaries(st.sampled_from("abcd"), st.sampled_from([0.25, 0.5, 1.0])),
    ),
    min_size=1,
    max_size=5,
)


@given(full_windows_strategy)
def test_window_best_of_equals_adding_every_window(
    windows: list[tuple[list[float], dict[str, float]]],
) -> None:
    # Each window scores every record (as the production result does); lexical only matches.
    concepts = "abcd"
    added = WindowBest.empty()
    for cosines, lexical in windows:
        added.add(
            [scored(c, cos, lexical.get(c, 0.0)) for c, cos in zip(concepts, cosines, strict=True)]
        )
    best_cosine = {c: max(window[0][i] for window in windows) for i, c in enumerate(concepts)}
    built = WindowBest.of(best_cosine, [lexical for _, lexical in windows])
    assert built == added


@given(windows_strategy, st.floats(-1.0, 1.0, allow_nan=False), st.integers(1, 6))
def test_rankings_ignore_window_order_and_never_accept_below_the_floor(
    windows: list[list[tuple[str, float, float]]], floor: float, limit: int
) -> None:
    results = []
    for order in (windows, list(reversed(windows))):
        best = WindowBest.empty()
        for window in order:
            best.add([scored(*item) for item in window])
        rankings = stage_rankings(best, per_channel_limit=limit, rrf_k=60, channel_weights=WEIGHTS)
        results.append(rankings)
        for ranking in rankings.values():
            chosen = accept(ranking, best.cosine, floor)
            assert chosen is None or best.cosine[chosen] >= floor
            assert chosen is not None or all(best.cosine[c] < floor for c in ranking)
    assert results[0] == results[1]

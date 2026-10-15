"""Window acceptance profiles and the N059 floor fit (R3-CONCEPT-RETRIEVAL; R-258, R-261)."""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from scripts.retrieval_eval.acceptance import (
    ACCEPTANCE_SCHEMA,
    AcceptanceError,
    FitSettings,
    Scored,
    fit_floor,
    fit_items,
    fit_record,
    load_acceptance_profile,
    profile_text,
)
from scripts.retrieval_eval.metrics import clopper_pearson_upper

SETTINGS = FitSettings(
    gap_minimum=0.05,
    placement=0.6,
    far_upper_bound=0.05,
    confidence=0.95,
    min_recall=0.5,
    bootstrap_samples=200,
    bootstrap_seed=11,
    max_bootstrap_sd=0.02,
)


def _items(negatives: list[float], positives: list[float]) -> list[Scored]:
    return [Scored(True, value, f"query:n{i}") for i, value in enumerate(negatives)] + [
        Scored(False, value, f"cluster:c{i % 7}") for i, value in enumerate(positives)
    ]


def _spread(low: float, high: float, count: int) -> list[float]:
    return [low + (high - low) * i / (count - 1) for i in range(count)]


def test_a_clear_gap_places_the_floor_inside_it() -> None:
    fit = fit_floor(_items(_spread(0.1, 0.5, 100), _spread(0.8, 0.95, 40)), SETTINGS)
    assert fit["rule"] == "margin"
    assert fit["gap"] == pytest.approx(fit["p10"] - fit["n95"])
    assert fit["floor"] == pytest.approx(fit["n95"] + 0.6 * fit["gap"])
    assert fit["false_accepts_at_floor"] == 0 and fit["recall_at_floor"] == 1.0
    assert not fit["not_useful"]
    assert fit["bootstrap"]["samples"] == 200 and fit["bootstrap"]["refused"] == 0
    # A non-default placement moves the floor.
    other = fit_floor(
        _items(_spread(0.1, 0.5, 100), _spread(0.8, 0.95, 40)), replace(SETTINGS, placement=0.2)
    )
    assert other["floor"] == pytest.approx(fit["n95"] + 0.2 * fit["gap"])


def test_a_gap_equal_to_the_minimum_uses_the_margin_rule() -> None:
    # Binary-exact values: N95 0.5, P10 0.75, gap exactly 0.25.
    items = _items([0.5] * 100, [0.75] * 40)
    assert fit_floor(items, replace(SETTINGS, gap_minimum=0.25))["rule"] == "margin"
    assert fit_floor(items, replace(SETTINGS, gap_minimum=0.375))["rule"] == "weak_separation"


def test_the_margin_rule_is_never_marked_not_useful() -> None:
    # Placement 1 puts the floor at P10, so the 3 positives below it miss: recall 37/40.
    positives = [0.5, 0.5, 0.5, *([0.75] * 37)]
    fit = fit_floor(
        _items([0.25] * 100, positives), replace(SETTINGS, placement=1.0, min_recall=1.0)
    )
    assert fit["rule"] == "margin" and fit["recall_at_floor"] == pytest.approx(37 / 40)
    assert not fit["not_useful"]


def test_overlap_takes_the_lowest_floor_that_bounds_the_false_accept_rate() -> None:
    negatives = _spread(0.1, 0.8, 120)
    fit = fit_floor(_items(negatives, _spread(0.5, 0.9, 40)), SETTINGS)
    assert fit["rule"] == "weak_separation"
    accepted = sum(1 for value in negatives if value >= fit["floor"])
    assert accepted == fit["false_accepts_at_floor"]
    assert fit["far_upper_at_floor"] == clopper_pearson_upper(accepted, 120, 0.95) <= 0.05
    # The next lower observed negative would break the bound.
    below = max(value for value in negatives if value < fit["floor"])
    looser = sum(1 for value in negatives if value >= below)
    assert clopper_pearson_upper(looser, 120, 0.95) > 0.05


def test_low_recall_at_the_weak_floor_is_not_useful() -> None:
    fit = fit_floor(_items(_spread(0.1, 0.8, 120), _spread(0.2, 0.75, 40)), SETTINGS)
    assert fit["rule"] == "weak_separation" and fit["recall_at_floor"] < 0.5
    assert fit["not_useful"]


def test_too_few_negatives_or_an_empty_side_are_refused() -> None:
    with pytest.raises(AcceptanceError, match="too few negatives"):
        fit_floor(_items([0.9, 0.95], [0.5, 0.6]), SETTINGS)
    with pytest.raises(AcceptanceError, match="negatives and positives"):
        fit_floor(_items([], [0.5]), SETTINGS)
    with pytest.raises(AcceptanceError, match="negatives and positives"):
        fit_floor(_items([0.5], []), SETTINGS)


@pytest.mark.parametrize("bad", [math.nan, math.inf])
def test_nan_or_positive_infinity_scores_are_refused(bad: float) -> None:
    with pytest.raises(AcceptanceError, match="NaN or \\+inf"):
        fit_floor(_items([*_spread(0.1, 0.5, 100), bad], _spread(0.8, 0.9, 10)), SETTINGS)


def test_an_unrankable_query_counts_as_a_miss_or_a_safe_negative() -> None:
    negatives = [*_spread(0.1, 0.5, 100), -math.inf]
    positives = [*_spread(0.8, 0.95, 39), -math.inf]
    fit = fit_floor(_items(negatives, positives), SETTINGS)
    assert fit["negatives"] == 101 and fit["positives"] == 40
    assert fit["recall_at_floor"] == pytest.approx(39 / 40)
    assert all(math.isfinite(fit[key]) for key in ("floor", "n95", "p10", "gap"))


def test_the_bootstrap_is_seeded() -> None:
    items = _items(_spread(0.1, 0.8, 120), _spread(0.5, 0.9, 40))
    first = fit_floor(items, SETTINGS)
    assert fit_floor(items, SETTINGS)["bootstrap"] == first["bootstrap"]
    other = fit_floor(items, replace(SETTINGS, bootstrap_seed=12))["bootstrap"]
    assert other != first["bootstrap"]
    assert first["bootstrap"]["stable"] == (first["bootstrap"]["sd"] <= 0.02)


@given(
    st.lists(st.floats(-1.0, 1.0, allow_nan=False), min_size=1, max_size=150),
    st.lists(st.floats(-1.0, 1.0, allow_nan=False), min_size=1, max_size=40),
    st.floats(0.01, 0.5),
)
def test_a_fitted_floor_always_honours_its_rule(
    negatives: list[float], positives: list[float], bound: float
) -> None:
    settings = replace(SETTINGS, far_upper_bound=bound, bootstrap_samples=5)
    try:
        fit = fit_floor(_items(negatives, positives), settings)
    except AcceptanceError:
        # Refused only when even zero false accepts cannot meet the bound.
        assert clopper_pearson_upper(0, len(negatives), 0.95) > bound
        return
    if fit["rule"] == "margin":
        assert fit["gap"] >= 0.05 and fit["n95"] <= fit["floor"] <= fit["p10"]
    else:
        assert fit["far_upper_at_floor"] <= bound
    assert fit["false_accepts_at_floor"] == sum(1 for v in negatives if v >= fit["floor"])


_SCORE = st.one_of(st.floats(-1.0, 1.0, allow_nan=False), st.just(-math.inf))


@given(
    st.lists(_SCORE, min_size=1, max_size=150),
    st.lists(_SCORE, min_size=1, max_size=40),
    st.floats(0.01, 1.0),
)
def test_the_weak_floor_is_the_lowest_candidate_that_bounds_the_rate(
    negatives: list[float], positives: list[float], bound: float
) -> None:
    # Brute force of the documented rule: every candidate, lowest first, one bound each.
    # A gap minimum above any cosine gap forces the weak-separation rule.
    settings = replace(SETTINGS, gap_minimum=3.0, far_upper_bound=bound, bootstrap_samples=1)
    finite = [value for value in negatives if math.isfinite(value)]
    candidates = {value for value in (*finite, *positives) if math.isfinite(value)}
    if finite:
        candidates.add(math.nextafter(max(finite), math.inf))
    expected = next(
        (
            floor
            for floor in sorted(candidates)
            if clopper_pearson_upper(
                sum(1 for value in negatives if value >= floor), len(negatives), 0.95
            )
            <= bound
        ),
        None,
    )
    try:
        fit = fit_floor(_items(negatives, positives), settings)
    except AcceptanceError:
        assert expected is None
        return
    assert fit["rule"] == "weak_separation" and fit["floor"] == expected


@pytest.mark.parametrize(
    "changes",
    [
        {"gap_minimum": -0.1},
        {"placement": 1.5},
        {"far_upper_bound": math.nan},
        {"min_recall": -0.1},
        {"confidence": 1.0},
        {"bootstrap_samples": 0},
        {"bootstrap_samples": True},
        {"max_bootstrap_sd": math.inf},
    ],
)
def test_fit_settings_are_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(AcceptanceError):
        replace(SETTINGS, **changes)


def _row(query_id: str, **changes: Any) -> dict[str, Any]:
    row = {
        "query_id": query_id,
        "stage": "dense",
        "side": "fit",
        "uncovered_script": False,
        "gold": [],
        "cluster": None,
        "gold_cosine": None,
        "max_order_cosine": 0.4,
    }
    row.update(changes)
    return row


def test_fit_items_keep_fit_side_gated_rows_of_one_stage() -> None:
    rows = [
        _row("n1"),
        _row("n2", max_order_cosine=None),
        _row("p1", gold=["a"], cluster="c1", gold_cosine=0.9),
        _row("p2", gold=["b"], cluster="c1", gold_cosine=None),
        _row("x1", stage="fused"),
        _row("x2", side="confirm"),
        _row("x3", uncovered_script=True),
    ]
    assert fit_items(rows, "dense") == [
        Scored(True, 0.4, "query:n1"),
        Scored(True, -math.inf, "query:n2"),
        Scored(False, 0.9, "cluster:c1"),
        Scored(False, -math.inf, "cluster:c1"),
    ]
    with pytest.raises(AcceptanceError, match="n3"):
        fit_items([_row("n3", max_order_cosine="0.4")], "dense")
    with pytest.raises(AcceptanceError, match="n4"):
        fit_items([_row("n4", max_order_cosine=True)], "dense")


def _profile(**changes: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "schema_id": ACCEPTANCE_SCHEMA,
        "query_identity": {"family": "qwen3_embedding"},
        "floors": {"dense": 0.7, "lexical": 0.65, "fused": 0.72},
        "fit": fit_record(SETTINGS),
    }
    payload.update(changes)
    return payload


def test_a_profile_round_trips_through_its_text(project_tmp: Path) -> None:
    path = project_tmp / "acceptance.yaml"
    path.write_text(yaml.safe_dump(_profile()), encoding="utf-8")
    profile = load_acceptance_profile(path)
    assert profile.floors.model_dump() == {"dense": 0.7, "lexical": 0.65, "fused": 0.72}
    assert profile.fit["procedure"] == "n059_step5_step7_v1"
    path.write_text(profile_text(profile), encoding="utf-8")
    assert load_acceptance_profile(path) == profile


@pytest.mark.parametrize(
    "payload",
    [
        _profile(schema_id="window_acceptance_v0"),
        _profile(query_identity={}),
        _profile(floors={"dense": 0.7, "lexical": 0.65}),
        _profile(floors={"dense": 0.7, "lexical": 0.65, "fused": 1.5}),
        _profile(floors={"dense": 0.7, "lexical": 0.65, "fused": True}),
        _profile(floors={"dense": 0.7, "lexical": 0.65, "fused": "0.7"}),
        _profile(extra="x"),
        {key: value for key, value in _profile().items() if key != "fit"},
        ["not", "a", "mapping"],
    ],
)
def test_invalid_profiles_are_refused(project_tmp: Path, payload: Any) -> None:
    path = project_tmp / "acceptance.yaml"
    path.write_text(yaml.safe_dump(payload), encoding="utf-8")
    with pytest.raises(AcceptanceError):
        load_acceptance_profile(path)


@pytest.mark.parametrize("embedder", ["qwen3", "gemma2"])
def test_the_committed_example_profiles_hold_their_fitted_floors(embedder: str) -> None:
    path = (
        Path(__file__).resolve().parents[2]
        / "configs"
        / "evaluation"
        / f"r3-window-acceptance-{embedder}.example.yaml"
    )
    profile = load_acceptance_profile(path)
    assert profile.fit["procedure"] == "n059_step5_step7_v1"
    for stage, floor in profile.floors.model_dump().items():
        assert profile.fit["stages"][stage]["floor"] == floor


def test_unreadable_profiles_are_refused(project_tmp: Path) -> None:
    with pytest.raises(AcceptanceError):
        load_acceptance_profile(project_tmp / "missing.yaml")
    path = project_tmp / "broken.yaml"
    path.write_text("floors: [unclosed", encoding="utf-8")
    with pytest.raises(AcceptanceError):
        load_acceptance_profile(path)

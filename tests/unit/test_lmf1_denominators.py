"""LMF-1 scoring denominators and registered row counts (run-2 review, part 6; offline only).

An unreadable reply, a missing verdict or a short arm must never make a result look better: each
case below fails a mutant that drops the row from its denominator or lets a short arm read done.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

from scripts import lmf1_experiment as harness
from scripts import lmf1_scoring as scoring

ROOT = Path(__file__).resolve().parents[2]
RUN_TWO = ROOT / "configs/evaluation/lmf2-experiment.example.yaml"
QUOTE = 64


@pytest.fixture(scope="module")
def two() -> harness.Lmf1Profile:
    return harness.load_profile(RUN_TWO)


@pytest.fixture(scope="module")
def inputs(two: harness.Lmf1Profile) -> harness.Inputs:
    return harness.load_inputs(ROOT, two)


def _read(row: Mapping[str, Any]) -> scoring.Prediction:
    content = scoring.oracle_payload(row).model_dump_json()
    return scoring.make_prediction(row["id"], row["prompt"], content, max_quote_characters=QUOTE)


def _unreadable(row: Mapping[str, Any], content: str | None = "not json") -> scoring.Prediction:
    return scoring.make_prediction(row["id"], row["prompt"], content, max_quote_characters=QUOTE)


def _covered_negation_row(
    inputs: harness.Inputs, *, list_right: bool, skip: tuple[str, ...] = ()
) -> Mapping[str, Any]:
    for row in inputs.rows:
        if row["id"] in skip:
            continue
        state = str(inputs.baseline.get(row["id"], {}).get("a1_prompt", "")).split(":")[0]
        if (
            row["in_list_scope"]
            and any(item["polarity"] == "negative" for item in row["items"])
            and state.startswith("tainted") == list_right
        ):
            return row
    raise AssertionError("the frozen set has no such row")


@pytest.mark.parametrize("list_right", [True, False])
@pytest.mark.parametrize("content", ["not json", None])
def test_an_unreadable_comparison_row_stays_in_the_t2_denominators(
    inputs: harness.Inputs, list_right: bool, content: str | None
) -> None:
    row = _covered_negation_row(inputs, list_right=list_right)
    out = scoring.score_polarity([row], {row["id"]: _unreadable(row, content)}, inputs.baseline)[
        "covered_comparison"
    ]
    assert out["negation_rows"] == 1 and out["model_agree_rows"] == 0
    assert out["list_right_rows"] == int(list_right)
    assert out["list_safe_model_unsafe_rows"] == 0  # an unreadable reply grants nothing


def test_a_model_that_cannot_read_the_rows_the_list_gets_right_misses_t2(
    two: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    lost = _covered_negation_row(inputs, list_right=True)
    read = _covered_negation_row(inputs, list_right=True, skip=(lost["id"],))
    predictions = {lost["id"]: _unreadable(lost), read["id"]: _read(read)}
    polarity = scoring.score_polarity([lost, read], predictions, inputs.baseline)
    result = scoring.evaluate_thresholds({"polarity": polarity}, two.thresholds.model_dump())
    # One agreeing row against two rows the list gets right (it read 1 against 1 before the fix).
    assert result["T2"]["met"] is False
    assert result["T1"]["met"] is False and result["T1"]["unusable_rows"] == 1


def test_a_row_without_two_usable_readings_is_not_stable(inputs: harness.Inputs) -> None:
    row = next(item for item in inputs.rows if len(item["items"]) >= 2)
    good = _read(row)
    count = len(row["items"])
    assert scoring.score_stability([row], {row["id"]: [good, good]})["rate"] == 1.0
    for repeats in ([good, _unreadable(row)], [_unreadable(row), _unreadable(row)], [good]):
        out = scoring.score_stability([row], {row["id"]: repeats})
        assert (out["items"], out["identical"], out["rate"]) == (count, 0, 0.0)
        assert out["rows_without_two_readings"] == 1
    # One stable row beside one that lost a reading cannot read as a perfect rate.
    other = next(item for item in inputs.rows if item["id"] != row["id"])
    mixed = scoring.score_stability(
        [row, other], {row["id"]: [good, good], other["id"]: [_read(other), _unreadable(other)]}
    )
    assert mixed["items"] == count + len(other["items"]) and mixed["identical"] == count
    assert mixed["rate"] is not None and mixed["rate"] < 1.0


@settings(max_examples=40, deadline=None)
@given(lost=st.lists(st.booleans(), min_size=1, max_size=6))
def test_stability_items_are_counted_for_every_row_whatever_was_lost(
    inputs: harness.Inputs, lost: list[bool]
) -> None:
    rows = list(inputs.rows[: len(lost)])
    repeats = {
        row["id"]: [_read(row), _unreadable(row) if drop else _read(row)]
        for row, drop in zip(rows, lost, strict=True)
    }
    out = scoring.score_stability(rows, repeats)
    assert out["items"] == sum(len(row["items"]) for row in rows)
    assert out["identical"] <= sum(
        len(r["items"]) for r, drop in zip(rows, lost, strict=True) if not drop
    )
    assert out["rows_without_two_readings"] == sum(lost)


def test_an_unreadable_row_blocks_t5_even_without_a_labelled_image(
    two: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    plain = next(row for row in inputs.rows if not scoring.row_images(row))
    imaged = next(row for row in inputs.rows if scoring.row_images(row))
    items = [
        (imaged["id"], _read(imaged), scoring.row_images(imaged)),
        (plain["id"], _unreadable(plain), []),
    ]
    images = scoring.score_images(items)
    assert images["found"] == images["gold"] and images["unusable_rows"] == 1
    verdict = scoring.evaluate_thresholds({"images": images}, two.thresholds.model_dump())["T5"]
    assert verdict["met"] is False and verdict["unusable_rows"] == 1
    clean = scoring.score_images(items[:1])
    assert (
        scoring.evaluate_thresholds({"images": clean}, two.thresholds.model_dump())["T5"]["met"]
        is True
    )


def test_the_t5_gap_counts_unreadable_rows(two: harness.Lmf1Profile) -> None:
    result = {"T5": {"met": False, "recall": 1.0, "precision": 1.0, "rows": 20, "unusable_rows": 2}}
    assert harness.threshold_gaps(result, two)["T5"] == pytest.approx(10.0)


def test_a_missing_merged_verdict_or_plan_is_a_miss_not_a_smaller_sample(
    inputs: harness.Inputs,
) -> None:
    rows = list(inputs.merged)
    concepts = sum(len(row["concepts"]) for row in rows)
    out = scoring.score_merged(rows, {}, {})
    assert out["verdict_total"] == out["plan_compared"] == concepts
    assert out["verdict_right"] == out["plan_agreement"] == 0 and out["plan_unread"] == concepts
    answered = {
        row["id"]: {c["concept_id"]: c["gold"] for c in row["concepts"]} for row in rows[:1]
    }
    partial = scoring.score_merged(rows, {}, answered)
    assert partial["verdict_total"] == concepts
    assert partial["verdict_right"] == len(rows[0]["concepts"])


def test_a_batch_call_without_an_answer_keeps_its_rows_in_the_denominators(
    two: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    unit = "b01"
    asked = harness.batch_plan(inputs, two)[0]
    evidence = {"h_batch": {unit: {"rows": asked, "answers": {}}}}
    report = harness.build_report(two, inputs, evidence, spent=1)
    batch = report["metrics"]["batch"]
    by_id = {row["id"]: row for row in inputs.rows}
    assert batch["rows_missing"] == len(asked)
    assert batch["items"] == sum(len(by_id[row_id]["items"]) for row_id in asked)
    assert batch["polarity_agree"] == 0 and batch["count_value_exact"] == 0
    assert batch["image_items"] == sum(
        1 for row_id in asked for item in by_id[row_id]["items"] if item.get("image")
    )
    assert "b01" not in report["row_counts"]["h_batch"]["missing"]
    assert len(report["row_counts"]["h_batch"]["missing"]) == 13


def _full(two: harness.Lmf1Profile, inputs: harness.Inputs) -> dict[str, dict[str, dict[str, Any]]]:
    from tests.unit.test_lmf1_experiment import _full_run_two_evidence

    return _full_run_two_evidence(two, inputs)


def test_a_complete_registered_run_reads_complete_and_lists_its_counts(
    two: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    report = harness.build_report(two, inputs, _full(two, inputs), spent=100)
    counts = report["row_counts"]
    assert counts["h_real"]["registered"] == counts["h_real"]["recorded"] == 80
    assert counts["h_stab"]["registered"] == counts["h_stab"]["recorded"] == 15
    assert counts["h_effort"]["registered"] == counts["h_effort"]["recorded"] == 40
    assert all(counts[arm]["complete"] for arm in ("h_real", "h_stab", "h_effort"))
    assert not counts["h_batch"]["complete"] and counts["h_batch"]["recorded"] == 0
    assert report["complete"] is True and report["passed"] is True


@pytest.mark.parametrize("arm", ["h_real", "h_stab"])
def test_a_short_gated_arm_reads_incomplete_and_never_passes(
    two: harness.Lmf1Profile, inputs: harness.Inputs, arm: str
) -> None:
    evidence = copy.deepcopy(_full(two, inputs))
    dropped = sorted(evidence[arm])[-1]
    del evidence[arm][dropped]
    if arm == "h_real":  # keep the T8 pairs whole so only the H-real count is short
        evidence["h_stab"].pop(dropped, None)
        evidence["h_effort"].pop(dropped, None)
    report = harness.build_report(two, inputs, evidence, spent=100)
    assert report["complete"] is False and report["passed"] is False
    assert report["verdict"] == "incomplete"
    assert dropped in report["row_counts"][arm]["missing"]
    assert report["row_counts"][arm]["complete"] is False


def test_a_unit_outside_the_registration_is_not_the_registered_experiment(
    two: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    evidence = copy.deepcopy(_full(two, inputs))
    planned = set(harness.select_h_real(inputs, two))
    stray = next(row for row in inputs.rows if row["id"] not in planned)
    from tests.unit.test_lmf1_experiment import _oracle_evidence

    evidence["h_real"].update(_oracle_evidence(two, inputs, [stray])["h_real"])
    report = harness.build_report(two, inputs, evidence, spent=100)
    assert report["row_counts"]["h_real"]["unregistered"] == [stray["id"]]
    assert report["complete"] is False and report["verdict"] == "incomplete"


def test_a_short_effort_arm_reads_incomplete_there_and_leaves_the_main_report_alone(
    two: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    evidence = copy.deepcopy(_full(two, inputs))
    for unit in sorted(evidence["h_effort"])[:7]:  # the run-2 shape: 33 of 40
        del evidence["h_effort"][unit]
    report = harness.build_report(two, inputs, evidence, spent=100)
    low = report["effort_low"]
    assert low["units"] == 33 and low["complete"] is False and low["passed"] is False
    assert low["verdict"] == "incomplete"
    assert report["row_counts"]["h_effort"]["registered"] == 40
    assert report["complete"] is True and report["passed"] is True


def test_a_profile_may_state_no_effort_arm_and_then_reports_none(
    two: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    raw = yaml.safe_load(RUN_TWO.read_text(encoding="utf-8"))
    raw["schema_version"] = harness.PROFILE_SCHEMA_V3
    raw["effort_arm"] = None
    three = harness.Lmf1Profile.model_validate(raw)
    assert three.effort_arm is None and three.verdict is not None
    assert harness.select_h_effort(inputs, three) == []
    assert "h_effort" not in harness.plan_report(three, inputs)
    assert "h_effort" not in harness.registered_units(three, inputs)
    evidence = _full(two, inputs)
    evidence.pop("h_effort")
    report = harness.build_report(three, inputs, evidence, spent=100)
    assert "effort_low" not in report and "h_effort" not in report["latency"]
    assert report["complete"] is True and report["passed"] is True
    assert report["verdict"] == "pass" and "h_effort" not in report["row_counts"]
    with pytest.raises(harness.Lmf1Error, match="no effort-low arm"):
        harness.merged_runtime(ROOT, three, arm="h_effort")


def test_a_v3_profile_refuses_an_omitted_effort_arm_or_verdict() -> None:
    raw = yaml.safe_load(RUN_TWO.read_text(encoding="utf-8"))
    raw["schema_version"] = harness.PROFILE_SCHEMA_V3
    raw["effort_arm"] = None
    harness.Lmf1Profile.model_validate(raw)
    without_arm = {k: v for k, v in raw.items() if k != "effort_arm"}
    without_verdict = {k: v for k, v in raw.items() if k != "verdict"}
    for broken in (without_arm, without_verdict):
        with pytest.raises(ValueError):
            harness.Lmf1Profile.model_validate(broken)
    stale = json.loads(json.dumps(raw))
    stale["schema_version"] = harness.PROFILE_SCHEMA_V2  # /2 still needs the arm block
    with pytest.raises(ValueError):
        harness.Lmf1Profile.model_validate(stale)


def test_rows_for_h_stab_and_h_effort_are_checked_against_the_arms_own_selection(
    two: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    paired = set(harness.select_h_real(inputs, two))
    for arm, own in (
        ("h_stab", harness.select_h_stab(inputs, two)),
        ("h_effort", harness.select_h_effort(inputs, two)),
    ):
        outside_arm = next(unit for unit in sorted(paired) if unit not in own)
        with pytest.raises(harness.Lmf1Error, match="own selection"):
            harness.main(
                [
                    *("run", "--profile", str(RUN_TWO.relative_to(ROOT)), "--arm", arm),
                    *("--rows", outside_arm, "--live", "--max-calls", "1"),
                ]
            )


def test_the_reproduced_run_two_shape_reads_incomplete_with_its_missing_units(
    two: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    """The committed run-2 layout: 80 / 14 / 8 / 15 recorded, effort 33 of 40."""

    expected = harness.registered_units(two, inputs)
    assert {arm: len(units) for arm, units in expected.items()} == {
        "h_real": 80,
        "h_batch": 14,
        "h_merged": 8,
        "h_stab": 15,
        "h_effort": 40,
    }

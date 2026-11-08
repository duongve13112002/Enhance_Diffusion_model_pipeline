"""C5/C6 regressions: explicit structured input, no models or provider calls."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import given
from hypothesis import strategies as st

import image_correction
from scripts import r3_refverify_replay as replay
from scripts import removal_flag_probe as removal
from scripts import wp13_planner_score as scorer
from scripts import wp13_qwen_live as qwen_runner
from scripts.r3_a0 import planner_only as planner
from scripts.r3_e2e import run_generation_e2e as driver
from scripts.r3_e2e import unblind_e2e_results as unblind
from scripts.retrieval_eval import build_concept_cards as cards
from scripts.retrieval_eval import concept_route_prompts as selection
from tests.support.c56_policy_fixtures import metric_targets


def test_source_origin() -> None:
    root = Path(__file__).resolve().parents[2]
    assert Path(image_correction.__file__).resolve().is_relative_to(root / "src")


@pytest.mark.parametrize(
    "missing", ["--request-text", "--requirement", "--rounds", "--max-calls", "--version"]
)
def test_replay_refuses_missing_intent_inputs(
    missing: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Labelled I/O doubles keep refusal causal: accepting a hidden default would return success.
    monkeypatch.setattr(replay, "load_reference", lambda *_args: object())
    monkeypatch.setattr(replay, "dry_run_report", lambda *_args: {})
    args = [
        "--project-root",
        str(tmp_path),
        "--reference-blob",
        "unused.png",
        "--reference-sha256",
        "0" * 64,
        "--max-image-pixels",
        "8",
        "--subject",
        "fixture",
        "--keyword",
        "fixture",
        "--request-text",
        "fixture",
        "--requirement",
        "entity:fixture",
        "--version",
        next(iter(replay.GENERATION_REFERENCE_VERIFY_TEMPLATES)),
        "--rounds",
        "1",
        "--max-calls",
        "0",
    ]
    index = args.index(missing)
    del args[index : index + 2]
    with pytest.raises(SystemExit) as error:
        replay.main(args)
    assert error.value.code == 2


def test_replay_refuses_an_empty_requirement_sequence() -> None:
    with pytest.raises(replay.ReplayError):
        replay.build_requirements([])


def test_planner_paid_cap_has_no_hidden_default(monkeypatch: pytest.MonkeyPatch) -> None:
    async def run(_args):
        return 0

    monkeypatch.setattr(planner, "run", run)
    args = [
        "--profile",
        "unused",
        "--project-root",
        ".",
        "--data-root",
        ".",
        "--route",
        "local",
        "--concurrency",
        "1",
        "--claude-ledger",
        "unused",
        "--gpu-sample-seconds",
        "1",
        "--out",
        "unused",
    ]
    with pytest.raises(SystemExit) as error:
        planner.main(args)
    assert error.value.code == 2
    assert planner.main([*args, "--max-calls", "0"]) == 0


def test_planner_accepts_a_paid_cap_above_the_removed_ceiling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run(args):
        assert args.max_calls == 23
        return 0

    monkeypatch.setattr(planner, "run", run)
    args = [
        "--profile",
        "unused",
        "--project-root",
        ".",
        "--data-root",
        ".",
        "--route",
        "claude",
        "--cases",
        "fixture",
        "--max-calls",
        "23",
        "--concurrency",
        "1",
        "--claude-ledger",
        "unused",
        "--gpu-sample-seconds",
        "1",
        "--out",
        "unused",
    ]
    assert planner.main(args) == 0


def test_qwen_record_refuses_an_unlabelled_evaluation_path() -> None:
    ledger = SimpleNamespace(
        requirements=[],
        planner_attempts=[],
        status=SimpleNamespace(value="complete"),
        planner_payload_version=None,
        diagnostics=[],
    )
    with pytest.raises(qwen_runner.RunnerError):
        qwen_runner._record({"id": "fixture"}, ledger, (), 4, 2)


@pytest.mark.parametrize(
    "route,cap,sample",
    [
        ("local", "-1", "1"),
        ("local", "1", "1"),
        ("claude", "0", "1"),
        ("claude", "-1", "1"),
        ("local", "0", "nan"),
        ("local", "0", "inf"),
    ],
)
def test_planner_invalid_operational_values_refuse_before_dispatch(
    route: str, cap: str, sample: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def forbidden(_args):
        raise AssertionError("invalid arguments must not dispatch")

    monkeypatch.setattr(planner, "run", forbidden)
    with pytest.raises(SystemExit) as error:
        planner.main(
            [
                "--profile",
                "unused",
                "--project-root",
                ".",
                "--data-root",
                ".",
                "--route",
                route,
                "--cases",
                "fixture",
                "--max-calls",
                cap,
                "--concurrency",
                "1",
                "--claude-ledger",
                "unused",
                "--gpu-sample-seconds",
                sample,
                "--out",
                "unused",
            ]
        )
    assert error.value.code == 2


def test_scorer_refuses_an_unlabelled_evaluation_path() -> None:
    from tests.unit.test_wp13_planner_score import documents

    gold, run = documents()
    del gold["cases"][0]["evaluation_path"]
    with pytest.raises(ValueError):
        scorer.score(gold, run)


@pytest.mark.parametrize(
    "relations", [("sibling",), ("broader", "unrelated"), ("narrower", "same")]
)
def test_model_relation_policy_is_configured(relations: tuple[str, ...]) -> None:
    prompt = next(p for p in selection.REGISTRY.values() if p.reply == "relations")
    assert selection.check_pick_relations(prompt, relations) == relations


@pytest.mark.parametrize("relations", [(), ("unknown",), ("same", "same"), (None,)])
def test_relation_policy_refuses_missing_invalid_and_duplicate_identifiers(relations) -> None:
    prompt = next(p for p in selection.REGISTRY.values() if p.reply == "relations")
    with pytest.raises(selection.route.RouteError):
        selection.check_pick_relations(prompt, relations)


@pytest.mark.parametrize("value", [None, True, "NaN", "Infinity", "-1", "not-a-cost"])
def test_paid_cost_never_defaults_to_zero(value) -> None:
    attempt = {} if value is None else {"settled_usd": value}
    with pytest.raises(cards.CardRunError):
        cards.recorded_settled_usd([{"attempts": [attempt]}])


def test_paid_cost_sums_all_attempts_and_excludes_proven_pre_call_refusals() -> None:
    rows = [
        {"attempts": [{"settled_usd": "0.25"}, {"settled_usd": "0.50"}]},
        {"attempts": [{"error": cards.CLIENT_REFUSED_ERROR}]},
    ]
    assert cards.recorded_settled_usd(rows) == 0.75


def test_gpu_probe_uses_the_supplied_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def completed(_command, **kwargs):
        assert kwargs["timeout"] == 23.5
        return SimpleNamespace(returncode=0, stdout="synthetic inventory\n")

    monkeypatch.setattr(driver.subprocess, "run", completed)
    assert driver.probe_gpu(23.5) == ["synthetic inventory"]


@pytest.mark.parametrize("value", [0, -1, True, float("nan"), float("inf")])
def test_gpu_probe_timeout_is_refused_before_loading_a_profile(value, tmp_path: Path) -> None:
    with pytest.raises(driver.E2EError) as error:
        asyncio.run(
            driver.run_live(
                project_root=tmp_path,
                config_path=Path("unused"),
                plan_path=Path("unused"),
                run_id="fixture",
                gpu_probe_timeout_seconds=value,
            )
        )
    assert error.value.code == "gpu_probe_timeout_invalid"


@pytest.mark.parametrize("key", sorted(metric_targets()))
def test_every_metric_target_is_required_and_overridable(key: str) -> None:
    original = metric_targets()
    changed = {**original, key: 0.123}
    assert unblind.validate_metric_targets(changed)[key] == 0.123
    del changed[key]
    with pytest.raises(unblind.ValidationError):
        unblind.validate_metric_targets(changed)


def test_nondefault_metric_targets_change_the_reported_gate() -> None:
    from tests.unit.test_e2e_label_tooling import _mixed_cases

    cases, prompts = _mixed_cases()
    targets = metric_targets()
    low = unblind.compute_protocol_metrics(
        cases, prompts, confidence_alpha=0.05, metric_targets={**targets, "m_req_sat": 0.0}
    )
    high = unblind.compute_protocol_metrics(
        cases, prompts, confidence_alpha=0.05, metric_targets={**targets, "m_req_sat": 1.0}
    )
    assert low["m_req_sat"]["passed"] is True
    assert high["m_req_sat"]["passed"] is False


@given(st.one_of(st.booleans(), st.text(), st.floats().filter(lambda x: not 0 <= x <= 1)))
def test_metric_targets_refuse_non_rates(value) -> None:
    targets = metric_targets()
    targets["r_noop"] = value
    with pytest.raises(unblind.ValidationError):
        unblind.validate_metric_targets(targets)


def test_partial_credit_is_a_required_effective_policy_value() -> None:
    from tests.unit.test_e2e_label_tooling import _mixed_cases

    cases, prompts = _mixed_cases()
    cases[0]["ratings_gen"]["requirements"][0] = "partly"
    policy = metric_targets()
    low = unblind.compute_protocol_metrics(
        cases, prompts, confidence_alpha=0.05, metric_targets={**policy, "partial_credit": 0.1}
    )
    high = unblind.compute_protocol_metrics(
        cases, prompts, confidence_alpha=0.05, metric_targets={**policy, "partial_credit": 0.9}
    )
    assert high["m_req_sat"]["k"] - low["m_req_sat"]["k"] == pytest.approx(0.8)
    del policy["partial_credit"]
    with pytest.raises(unblind.ValidationError):
        unblind.compute_protocol_metrics(
            cases, prompts, confidence_alpha=0.05, metric_targets=policy
        )


def test_removed_deadline_and_budget_caps_do_not_override_required_plan_values() -> None:
    from tests.unit.test_r3_e2e_generation_driver import _case_dict, _plan_dict

    raw = _plan_dict(cases=[_case_dict("fixture", "fixture")])
    raw.update(
        job_deadline_seconds=900_000,
        run_deadline_seconds=1_000_000,
        cancel_grace_seconds=7_200,
        poll_interval_seconds=120,
        inter_job_cooldown_seconds=7_200,
        gemini_success_budget=2_000,
    )
    raw["cases"][0]["n"] = 32
    parsed = driver.parse_plan(raw)
    assert parsed.gemini_success_budget == 2_000
    assert parsed.job_deadline_seconds == 900_000
    assert parsed.cases[0].n == 32


@pytest.mark.parametrize("minimum", [0, -1, True])
def test_probe_minimum_must_be_a_positive_integer(minimum) -> None:
    with pytest.raises(removal.ProbeError):
        removal.check_fixture(
            {"schema": removal.FIXTURE_SCHEMA, "probe": {}, "cases": []}, minimum_cases=minimum
        )


def test_probe_minimum_is_required_and_nondefault() -> None:
    from tests.unit.test_removal_flag_probe import document

    assert removal.check_fixture(document(), minimum_cases=1)
    with pytest.raises(removal.ProbeError):
        removal.check_fixture(document(), minimum_cases=31)
    with pytest.raises(TypeError):
        removal.check_fixture(document())

"""Negation VLM spike: call cap, failure stop, reply refusal, batching and scoring.

R3-NEGATION-VLM-SPIKE (R-261, decision 406). The scripted ``OracleDouble`` stands in for the
Claude client; no network call is made and nothing here is live evidence.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from scripts import negation_vlm_spike as spike

LANGUAGES = ("xa", "xb", "xc")


def make_cases(count: int = 8) -> list[spike.Case]:
    cases = []
    for index in range(count):
        concepts = (
            spike.Concept("c1", f"thing{index}", "wanted"),
            spike.Concept("c2", f"other{index}", "excluded"),
        )
        if index % 4 == 3:
            concepts += (spike.Concept("c3", f"maybe{index}", "unclear"),)
        cases.append(
            spike.Case(
                f"k{index:02d}",
                LANGUAGES[index % len(LANGUAGES)],
                "plain" if index % 2 else "control",
                f"prompt {index}",
                concepts,
            )
        )
    return cases


def run(
    events: tuple[str, ...],
    *,
    batch_count: int = 4,
    cap: int = 6,
    failures: int = 3,
    only: list[int] | None = None,
    already: int = 0,
) -> tuple[spike.RunState, spike.OracleDouble, list[spike.Case]]:
    cases = make_cases()
    double = spike.OracleDouble(events, cases)
    state = asyncio.run(
        spike.run_calls(
            spike.plan_batches(cases, batch_count, 7),
            double,
            system_text="system",
            run_id="t",
            max_billed_calls=cap,
            max_consecutive_failures=failures,
            max_reason_characters=40,
            only_batches=only,
            already_billed=already,
        )
    )
    return state, double, cases


def test_every_batch_is_called_once_and_scored_when_all_succeed() -> None:
    state, double, cases = run(())
    assert (state.billed, state.failures_total, state.stopped) == (4, 0, None)
    assert double.calls == 4
    result = spike.score(cases, spike.merged_verdicts(state))
    assert result["missing_concepts"] == []
    assert result["overall"]["accuracy"] == 1.0


def test_the_cap_of_billed_calls_stops_the_run_before_the_next_call() -> None:
    state, double, cases = run((), batch_count=8, cap=6)
    assert (state.billed, double.calls) == (6, 6)
    assert state.stopped == "billed-call cap reached"
    result = spike.score(cases, spike.merged_verdicts(state))
    unreached = spike.plan_batches(cases, 8, 7)[6:]
    assert len(result["missing_concepts"]) == sum(
        len(case.concepts) for batch in unreached for case in batch
    )


def test_calls_already_billed_in_the_run_log_count_toward_the_cap() -> None:
    state, double, _ = run((), batch_count=4, cap=6, already=5)
    assert (state.billed, double.calls) == (6, 1)
    assert state.stopped == "billed-call cap reached"


def test_failed_calls_are_retried_and_do_not_count() -> None:
    state, double, _ = run(("fail", "fail", "ok"))
    assert (state.billed, state.failures_total) == (4, 2)
    assert double.calls == 6
    assert state.stopped is None


def test_three_consecutive_failures_stop_the_run_with_nothing_billed() -> None:
    state, double, cases = run(("fail",) * 10)
    assert (state.billed, state.failures_total, double.calls) == (0, 3, 3)
    assert state.stopped == "3 consecutive failures"
    assert len(spike.score(cases, spike.merged_verdicts(state))["missing_concepts"]) == sum(
        len(c.concepts) for c in cases
    )


def test_the_failure_limit_is_a_profile_value() -> None:
    state, double, _ = run(("fail",) * 10, failures=5)
    assert (state.failures_total, double.calls) == (5, 5)
    assert state.stopped == "5 consecutive failures"


def test_a_success_resets_the_consecutive_failure_count() -> None:
    state, _, _ = run(("fail", "fail", "ok", "fail", "fail", "ok"))
    assert state.stopped is None
    assert state.failures_total == 4


def test_a_fatal_error_stops_the_run_at_once_without_retry() -> None:
    state, double, _ = run(("ok", "fatal", "ok"))
    assert (double.calls, state.billed) == (2, 1)
    assert state.stopped == "fatal: double:fatal"
    assert sorted(state.verdicts) == [0]


def test_a_billed_unusable_reply_counts_toward_the_cap_and_is_not_retried() -> None:
    state, double, cases = run(("billed_bad",))
    assert (state.billed, state.failures_total, double.calls) == (4, 1, 4)
    assert sorted(state.verdicts) == [1, 2, 3]
    assert state.attempts[0]["billed"] is True
    assert state.attempts[0]["usable"] is False
    missing = spike.score(cases, spike.merged_verdicts(state))["missing_concepts"]
    assert missing and all(item.split("/")[0] in {c.case_id for c in cases} for item in missing)


def test_only_the_selected_batches_are_called() -> None:
    state, double, _ = run((), only=[2])
    assert (double.calls, sorted(state.verdicts)) == (1, [2])
    with pytest.raises(spike.SpikeError):
        run((), only=[9])


def valid_payload(batch: tuple[spike.Case, ...]) -> dict[str, Any]:
    return {
        "cases": [
            {
                "case_id": case.case_id,
                "concepts": [
                    {"concept_id": c.concept_id, "reason": "ok", "verdict": c.gold}
                    for c in case.concepts
                ],
            }
            for case in batch
        ]
    }


def mutate_drop_case(payload: dict[str, Any]) -> None:
    payload["cases"].pop()


def mutate_repeat_case(payload: dict[str, Any]) -> None:
    payload["cases"].append(copy.deepcopy(payload["cases"][0]))


def mutate_unknown_case(payload: dict[str, Any]) -> None:
    payload["cases"][0]["case_id"] = "zz99"


def mutate_drop_concept(payload: dict[str, Any]) -> None:
    payload["cases"][0]["concepts"].pop()


def mutate_unknown_concept(payload: dict[str, Any]) -> None:
    payload["cases"][0]["concepts"][0]["concept_id"] = "c9"


def mutate_repeat_concept(payload: dict[str, Any]) -> None:
    payload["cases"][0]["concepts"][1] = copy.deepcopy(payload["cases"][0]["concepts"][0])


def mutate_verdict(payload: dict[str, Any]) -> None:
    payload["cases"][0]["concepts"][0]["verdict"] = "maybe"


def mutate_uppercase_verdict(payload: dict[str, Any]) -> None:
    payload["cases"][0]["concepts"][0]["verdict"] = "Wanted"


def mutate_empty_reason(payload: dict[str, Any]) -> None:
    payload["cases"][0]["concepts"][0]["reason"] = "  "


def mutate_long_reason(payload: dict[str, Any]) -> None:
    payload["cases"][0]["concepts"][0]["reason"] = "x" * 41


def mutate_extra_key(payload: dict[str, Any]) -> None:
    payload["cases"][0]["note"] = "extra"


def mutate_extra_concept_key(payload: dict[str, Any]) -> None:
    payload["cases"][0]["concepts"][0]["confidence"] = 1


def mutate_extra_top_key(payload: dict[str, Any]) -> None:
    payload["extra"] = []


@pytest.mark.parametrize(
    "mutate",
    [
        mutate_drop_case,
        mutate_repeat_case,
        mutate_unknown_case,
        mutate_drop_concept,
        mutate_unknown_concept,
        mutate_repeat_concept,
        mutate_verdict,
        mutate_uppercase_verdict,
        mutate_empty_reason,
        mutate_long_reason,
        mutate_extra_key,
        mutate_extra_concept_key,
        mutate_extra_top_key,
    ],
)
def test_the_reply_validator_refuses_every_malformed_reply(mutate: Any) -> None:
    batch = tuple(make_cases(4))
    validate = spike.make_validator(batch, 40)
    payload = valid_payload(batch)
    assert len(validate(payload)) == sum(len(c.concepts) for c in batch)
    mutate(payload)
    with pytest.raises(ValueError):
        validate(payload)


def test_the_reply_validator_refuses_non_object_shapes() -> None:
    validate = spike.make_validator(tuple(make_cases(2)), 40)
    for payload in ({"cases": "x"}, {"cases": [1]}, {}, {"cases": [{"case_id": "k00"}]}):
        with pytest.raises(ValueError):
            validate(payload)


def test_the_response_schema_closes_the_verdict_vocabulary() -> None:
    schema = spike.response_schema(40)
    concept = schema["properties"]["cases"]["items"]["properties"]["concepts"]["items"]
    assert concept["properties"]["verdict"]["enum"] == ["wanted", "excluded", "unclear"]
    assert concept["required"] == ["concept_id", "reason", "verdict"]
    assert concept["properties"]["reason"]["maxLength"] == 40
    assert concept["additionalProperties"] is False


def test_scoring_counts_a_false_wanted_on_an_excluded_concept() -> None:
    state, _, cases = run(("wrong",) * 4)
    result = spike.score(cases, spike.merged_verdicts(state))
    overall = result["overall"]
    assert overall["false_wanted"] == overall["gold_excluded"] == 8
    assert overall["false_wanted_rate"] == 1.0
    assert overall["false_excluded"] == 0
    assert overall["accuracy"] == 8 / 16
    assert len(result["false_wanted_items"]) == 8
    assert 0.6 < overall["false_wanted_wilson95_upper"] <= 1.0 + 1e-9


def test_scoring_scores_gold_unclear_separately_and_slices_by_language_and_form() -> None:
    state, _, cases = run(())
    result = spike.score(cases, spike.merged_verdicts(state))
    assert result["gold_unclear"] == {"n": 2, "predicted": {"unclear": 2}}
    assert result["overall"]["n"] == 16
    assert set(result["by_language"]) == set(LANGUAGES)
    assert set(result["by_form"]) == {"plain", "control"}
    assert sum(item["n"] for item in result["by_language"].values()) == 16
    assert result["overall"]["false_wanted_wilson95_upper"] > 0.0


def test_scoring_counts_false_excluded_and_unclear_on_determinate_concepts() -> None:
    cases = make_cases(2)
    verdicts = {
        ("k00", "c1"): spike.Judgement("excluded", "r"),
        ("k00", "c2"): spike.Judgement("unclear", "r"),
        ("k01", "c1"): spike.Judgement("wanted", "r"),
        ("k01", "c2"): spike.Judgement("excluded", "r"),
    }
    overall = spike.score(cases, verdicts)["overall"]
    assert (overall["false_excluded"], overall["unclear_on_determinate"]) == (1, 1)
    assert (overall["false_wanted"], overall["correct"], overall["n"]) == (0, 2, 4)


def test_scoring_rates_are_none_without_denominators() -> None:
    overall = spike.score(make_cases(2), {})["overall"]
    assert overall["accuracy"] is None
    assert overall["false_wanted_rate"] is None
    assert overall["false_wanted_wilson95_upper"] is None


def test_batches_spread_every_language_and_are_deterministic() -> None:
    cases = make_cases(8)
    first = spike.plan_batches(cases, 2, 11)
    assert first == spike.plan_batches(cases, 2, 11)
    assert sorted(c.case_id for batch in first for c in batch) == [c.case_id for c in cases]
    assert all({c.lang for c in batch} == set(LANGUAGES) for batch in first)
    other = spike.plan_batches(cases, 2, 12)
    assert [c.case_id for c in first[0]] != [c.case_id for c in other[0]] or [
        c.case_id for c in first[1]
    ] != [c.case_id for c in other[1]]


def test_the_batch_count_is_a_value_and_out_of_range_counts_are_refused() -> None:
    cases = make_cases(8)
    assert len(spike.plan_batches(cases, 5, 1)) == 5
    for count in (0, 9):
        with pytest.raises(spike.SpikeError):
            spike.plan_batches(cases, count, 1)


def test_the_user_message_carries_no_gold_language_or_form() -> None:
    text = spike.user_text(tuple(make_cases(2)))
    payload = json.loads(text)
    assert set(payload["cases"][0]) == {"case_id", "prompt", "concepts"}
    assert set(payload["cases"][0]["concepts"][0]) == {"concept_id", "name"}
    for word in ("gold", "wanted", "excluded", "plain", "control", "lang", "form"):
        assert word not in text


def case_line(**overrides: Any) -> str:
    row: dict[str, Any] = {
        "case_id": "a1",
        "lang": "en",
        "form": "plain",
        "prompt": "p",
        "concepts": [{"concept_id": "c1", "name": "n", "gold": "wanted"}],
    }
    row |= overrides
    return json.dumps(row)


@pytest.mark.parametrize(
    "bad",
    [
        case_line(case_id="bad id"),
        case_line(prompt=""),
        case_line(concepts=[]),
        case_line(concepts=[{"concept_id": "c1", "name": "n", "gold": "maybe"}]),
        case_line(concepts=[{"concept_id": "c1", "name": "n"}]),
        case_line(extra=1),
        case_line(concepts=[{"concept_id": "c1", "name": "n", "gold": "wanted", "hint": "x"}]),
        "{not json",
    ],
)
def test_the_case_parser_refuses_a_malformed_row(bad: str) -> None:
    with pytest.raises(spike.SpikeError):
        spike.parse_cases(bad.encode())


def test_the_case_parser_refuses_duplicate_ids_and_an_empty_set() -> None:
    with pytest.raises(spike.SpikeError):
        spike.parse_cases((case_line() + "\n" + case_line()).encode())
    with pytest.raises(spike.SpikeError):
        spike.parse_cases(b"\n")
    assert len(spike.parse_cases((case_line() + "\n" + case_line(case_id="a2")).encode())) == 2


def test_a_changed_file_is_refused_by_its_frozen_hash(tmp_path: Path) -> None:
    path = tmp_path / "cases.jsonl"
    path.write_bytes(case_line().encode())
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert spike.read_bound(path, digest, "cases") == path.read_bytes()
    path.write_bytes(case_line(prompt="changed").encode())
    with pytest.raises(spike.SpikeError):
        spike.read_bound(path, digest, "cases")


def test_paths_that_leave_the_project_root_are_refused(tmp_path: Path) -> None:
    assert spike.inside(tmp_path, "a/b") == (tmp_path / "a" / "b").resolve()
    with pytest.raises(spike.SpikeError):
        spike.inside(tmp_path, "../elsewhere")


def profile_values(**overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "schema_version": spike.PROFILE_SCHEMA,
        "runtime_profile": "./configs/x.yaml",
        "cases_path": "./data/cases.jsonl",
        "cases_sha256": "a" * 64,
        "prompt_path": "./prompts/p.txt",
        "prompt_sha256": "b" * 64,
        "prompt_revision": "rev1",
        "claude_role": "verification",
        "escalation_trigger": "per_request",
        "model_id": "claude-haiku-5-5",
        "batch_count": 5,
        "shuffle_seed": 3,
        "max_billed_calls": 6,
        "max_consecutive_failures": 3,
        "call_deadline_seconds": 120.0,
        "max_reason_characters": 160,
        "output_directory": "./runs/negation-vlm-spike",
    }
    return values | overrides


def test_the_committed_example_profile_is_valid_and_states_the_decision_406_cap() -> None:
    path = (
        Path(__file__).resolve().parents[2]
        / "configs/evaluation/r3-negation-vlm-spike.example.yaml"
    )
    profile = spike.SpikeProfile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    assert (profile.max_billed_calls, profile.max_consecutive_failures) == (6, 3)
    assert profile.model_id == "claude-haiku-5-5"


def test_a_profile_refuses_any_missing_or_unknown_or_invalid_value() -> None:
    assert spike.SpikeProfile.model_validate(profile_values()).batch_count == 5
    assert spike.SpikeProfile.model_validate(profile_values(batch_count=2)).batch_count == 2
    for key in profile_values():
        values = profile_values()
        del values[key]
        with pytest.raises(ValueError):
            spike.SpikeProfile.model_validate(values)
    for bad in (
        {"extra": 1},
        {"max_billed_calls": 0},
        {"max_billed_calls": "6"},
        {"max_consecutive_failures": 0},
        {"call_deadline_seconds": 0.0},
        {"cases_sha256": "xyz"},
        {"schema_version": "other"},
    ):
        with pytest.raises(ValueError):
            spike.SpikeProfile.model_validate(profile_values(**bad))


def write_project(root: Path) -> Path:
    (root / "data").mkdir()
    (root / "prompts").mkdir()
    (root / "configs").mkdir()
    cases = root / "data" / "cases.jsonl"
    cases.write_text(
        "\n".join(case_line(case_id=f"a{i}") for i in range(4)) + "\n", encoding="utf-8"
    )
    prompt = root / "prompts" / "p.txt"
    prompt.write_text("system", encoding="utf-8")
    profile = root / "configs" / "spike.yaml"
    profile.write_text(
        yaml.safe_dump(
            profile_values(
                cases_sha256=hashlib.sha256(cases.read_bytes()).hexdigest(),
                prompt_sha256=hashlib.sha256(prompt.read_bytes()).hexdigest(),
                batch_count=2,
            )
        ),
        encoding="utf-8",
    )
    return profile


def test_the_paid_command_refuses_without_the_cap_confirmation_before_any_client(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = write_project(tmp_path)
    base = ["run", "--project-root", str(tmp_path), "--profile", str(profile)]
    for extra in ([], ["--run-id", "r"], ["--run-id", "r", "--confirm-paid-calls", "5"]):
        assert spike.main([*base, *extra]) == 2
    assert "refused" in capsys.readouterr().out
    assert not (tmp_path / "runs").exists()


def test_the_dry_run_command_writes_raw_responses_and_scores_under_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = write_project(tmp_path)
    arguments = ["--project-root", str(tmp_path), "--profile", str(profile)]
    assert spike.main(["dry-run", *arguments, "--scenario", "oracle"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert (report["billed"], report["accuracy"], report["double_calls"]) == (2, 1.0, 2)
    directory = tmp_path / "runs" / "negation-vlm-spike" / "dry-oracle"
    assert sorted(path.name for path in (directory / "responses").iterdir()) == [
        "batch-00.attempt-01.json",
        "batch-01.attempt-01.json",
    ]
    scores = json.loads((directory / "scores.json").read_text(encoding="utf-8"))
    assert scores["run"]["billed_calls"] == 2
    assert len((directory / "attempts.jsonl").read_text(encoding="utf-8").splitlines()) == 2


def test_compare_reports_agreement_and_differences_of_two_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = write_project(tmp_path)
    arguments = ["--project-root", str(tmp_path), "--profile", str(profile)]
    assert spike.main(["dry-run", *arguments, "--scenario", "oracle"]) == 0
    assert spike.main(["dry-run", *arguments, "--scenario", "wrong"]) == 0
    capsys.readouterr()
    same = ["--run-id", "dry-oracle", "--other-run-id", "dry-oracle"]
    assert spike.main(["compare", *arguments, *same]) == 0
    assert json.loads(capsys.readouterr().out)["agreement"] == 1.0
    # The synthetic set has only wanted concepts, so the wrong double changes nothing: 4 shared.
    other = ["--run-id", "dry-oracle", "--other-run-id", "dry-wrong"]
    assert spike.main(["compare", *arguments, *other]) == 0
    assert json.loads(capsys.readouterr().out)["shared"] == 4
    missing = ["--run-id", "dry-oracle", "--other-run-id", "nope"]
    assert spike.main(["compare", *arguments, *missing]) == 2
    assert spike.main(["compare", *arguments, "--run-id", "dry-oracle"]) == 2


def test_the_dry_run_scenarios_reach_the_cap_and_the_failure_stop(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    profile = write_project(tmp_path)
    arguments = ["--project-root", str(tmp_path), "--profile", str(profile)]
    reports = {}
    for scenario in ("outage", "unusable", "wrong"):
        assert spike.main(["dry-run", *arguments, "--scenario", scenario]) == 0
        reports[scenario] = json.loads(capsys.readouterr().out)
    assert reports["outage"]["stopped"] == "3 consecutive failures"
    assert reports["outage"]["billed"] == 0
    assert reports["unusable"]["billed"] == 2 and reports["unusable"]["batches_scored"] == [1]
    assert reports["wrong"]["false_wanted"] == reports["wrong"]["gold_excluded"] == 0

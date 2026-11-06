"""Offline tests of the LMF-1 harness and scorer (labelled doubles only; no call, no credential)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.config import RuntimeSettings
from image_correction.language_fields import (
    LanguageFieldsAuthorityError,
    verify_authority_entries,
)
from image_correction.paths import ProjectPaths
from scripts import lmf1_experiment as harness
from scripts import lmf1_scoring as scoring

ROOT = Path(__file__).resolve().parents[2]
PROFILE = ROOT / "configs/evaluation/lmf1-experiment.example.yaml"
FIXTURES = ROOT / "tests/fixtures/lmf1"


@pytest.fixture(scope="module")
def profile() -> harness.Lmf1Profile:
    return harness.load_profile(PROFILE)


@pytest.fixture(scope="module")
def inputs(profile: harness.Lmf1Profile) -> harness.Inputs:
    return harness.load_inputs(ROOT, profile)


def test_example_profile_loads_and_every_pin_matches(
    profile: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    assert len(inputs.rows) == 84
    assert len(inputs.enhancer) == 12
    assert len(inputs.merged) == 8
    assert profile.max_billed_calls == 150
    assert profile.pool_563_used_before + 1 <= profile.pool_563_total


@pytest.mark.parametrize(
    "field",
    [
        "manifest_sha256",
        "baseline_sha256",
        "enhancer_sha256",
        "merged_sha256",
        "batch_prompt_sha256",
    ],
)
def test_a_pin_mismatch_is_refused(profile: harness.Lmf1Profile, field: str) -> None:
    broken = profile.model_copy(update={field: "0" * 64})
    with pytest.raises(harness.Lmf1Error, match="pinned sha256"):
        harness.load_inputs(ROOT, broken)


def test_a_path_outside_the_project_is_refused(profile: harness.Lmf1Profile) -> None:
    broken = profile.model_copy(update={"enhancer_path": "../outside.jsonl"})
    with pytest.raises(harness.Lmf1Error, match="leaves the project root"):
        harness.load_inputs(ROOT, broken)


def test_a_manifest_that_is_not_frozen_is_refused(
    profile: harness.Lmf1Profile, tmp_path: Path
) -> None:
    target = tmp_path / "tests/fixtures/lmf1"
    shutil.copytree(FIXTURES, target)
    manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    manifest["status"] = "draft"
    data = (json.dumps(manifest, indent=1) + "\n").encode()
    (target / "manifest.json").write_bytes(data)
    pinned = profile.model_copy(update={"manifest_sha256": hashlib.sha256(data).hexdigest()})
    with pytest.raises(harness.Lmf1Error, match="not frozen"):
        harness.load_inputs(tmp_path, pinned)


def test_a_changed_frozen_row_file_is_refused(profile: harness.Lmf1Profile, tmp_path: Path) -> None:
    target = tmp_path / "tests/fixtures/lmf1"
    shutil.copytree(FIXTURES, target)
    with (target / "dev.jsonl").open("ab") as handle:
        handle.write(b"\n")
    with pytest.raises(harness.Lmf1Error, match=r"LMF-1 file dev\.jsonl"):
        harness.load_inputs(tmp_path, profile)


def test_profile_refuses_a_missing_or_unknown_field(tmp_path: Path) -> None:
    raw = yaml.safe_load(PROFILE.read_text(encoding="utf-8"))
    mutations: list[Callable[[dict[str, Any]], object]] = [
        lambda d: d.pop("max_billed_calls"),
        lambda d: d.update(surprise=1),
    ]
    for mutate in mutations:
        broken = json.loads(json.dumps(raw))
        mutate(broken)
        path = tmp_path / "profile.yaml"
        path.write_text(yaml.safe_dump(broken), encoding="utf-8")
        with pytest.raises(harness.Lmf1Error, match="refused"):
            harness.load_profile(path)


def test_profile_override_changes_the_plan(
    profile: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    base = harness.plan_report(profile, inputs)
    smaller = harness.plan_report(profile.model_copy(update={"h_real_rows": 30}), inputs)
    assert smaller["h_real"]["rows"] < base["h_real"]["rows"]
    bigger_batches = harness.plan_report(
        profile.model_copy(update={"h_batch_rows_per_call": 12}), inputs
    )
    assert bigger_batches["h_batch"]["calls"] < base["h_batch"]["calls"]


def test_the_experiment_plan_fits_the_cap(
    profile: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    plan = harness.plan_report(profile, inputs)
    worst = (
        plan["h_real"]["worst_case_calls"]
        + plan["h_batch"]["calls"]
        + plan["h_merged"]["calls"]
        + plan["h_stab"]["calls"]
    )
    assert worst <= profile.max_billed_calls
    assert plan["h_stab"]["runs_only_on_a_later_go"] is True


def test_selection_is_deterministic_and_keeps_every_enhancer_source(
    profile: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    first = harness.select_h_real(inputs, profile)
    assert first == harness.select_h_real(inputs, profile)
    assert {row["source_id"] for row in inputs.enhancer} <= set(first)
    assert len(first) == len(set(first)) == profile.h_real_rows
    other = harness.select_h_real(inputs, profile.model_copy(update={"h_real_seed": 1}))
    assert set(other) != set(first)
    stab = harness.select_h_stab(inputs, profile)
    assert stab and len(stab) <= profile.h_stab_rows
    assert all(
        set(row["tags"]) & set(profile.stability_tags) for row in inputs.rows if row["id"] in stab
    )


def test_batches_cover_every_row_once(profile: harness.Lmf1Profile, inputs: harness.Inputs) -> None:
    batches = harness.batch_plan(inputs, profile)
    flat = [item for batch in batches for item in batch]
    assert sorted(flat) == sorted(row["id"] for row in inputs.rows)
    assert all(len(batch) <= profile.h_batch_rows_per_call for batch in batches)


def _oracle_batch_reply(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    reply: list[dict[str, Any]] = []
    for row in rows:
        answers = []
        for index, item in enumerate(row["items"]):
            answer: dict[str, Any] = {"item": index, "polarity": item["polarity"]}
            if item.get("count"):
                answer["count_value"] = item["count"]["value"]
                answer["count_unit"] = item["count"]["unit"]
            if item.get("image"):
                answer["image_index"] = item["image"]["index"]
            answers.append(answer)
        reply.append({"row": row["id"], "items": answers})
    return {"rows": reply}


def test_batch_validator_accepts_a_complete_reply_and_refuses_the_rest(
    inputs: harness.Inputs,
) -> None:
    rows = list(inputs.rows[:3])
    validate = harness.batch_validator(rows)
    good = _oracle_batch_reply(rows)
    parsed = validate(good)
    assert set(parsed) == {row["id"] for row in rows}
    missing_item = json.loads(json.dumps(good))
    missing_item["rows"][0]["items"].pop()
    unknown_row = json.loads(json.dumps(good))
    unknown_row["rows"][0]["row"] = "nope"
    extra_key = json.loads(json.dumps(good))
    extra_key["rows"][0]["items"][0]["note"] = "x"
    bad_enum = json.loads(json.dumps(good))
    bad_enum["rows"][0]["items"][0]["polarity"] = "maybe"
    missing_row = {"rows": good["rows"][:-1]}
    for broken in (missing_item, unknown_row, extra_key, bad_enum, missing_row, {"rows": "x"}, {}):
        with pytest.raises(ValueError):
            validate(broken)


def test_batch_score_counts_agreement_and_the_dangerous_direction(inputs: harness.Inputs) -> None:
    rows = list(inputs.rows)
    oracle = {
        row_id: {int(i): a for i, a in zip(range(len(entry["items"])), entry["items"], strict=True)}
        for entry in _oracle_batch_reply(rows)["rows"]
        for row_id in [entry["row"]]
    }
    totals = harness.score_batch(rows, oracle)
    assert totals["polarity_agree"] == totals["items"] > 0
    assert totals["false_affirmative"] == 0
    flipped = json.loads(
        json.dumps({k: {str(i): a for i, a in v.items()} for k, v in oracle.items()})
    )
    target = next(row for row in rows if any(i["polarity"] == "negative" for i in row["items"]))
    index = next(n for n, i in enumerate(target["items"]) if i["polarity"] == "negative")
    flipped[target["id"]][str(index)]["polarity"] = "affirmative"
    again = harness.score_batch(
        rows, {k: {int(i): a for i, a in v.items()} for k, v in flipped.items()}
    )
    assert again["false_affirmative"] == 1
    assert again["polarity_agree"] == totals["polarity_agree"] - 1


class _Counter:
    """A labelled double of the ledger counter: every unit the runner starts spends one call."""

    def __init__(self, start: int = 0) -> None:
        self.value = start


def _run(
    units: list[str],
    results: dict[str, bool],
    counter: _Counter,
    *,
    cap: int,
    stage: int,
    failures: int = 3,
    fatal: set[str] | None = None,
) -> tuple[harness.RunSummary, list[str]]:
    seen: list[str] = []

    async def execute(unit: str) -> harness.UnitOutcome:
        counter.value += 1
        seen.append(unit)
        return harness.UnitOutcome(unit, results.get(unit, True), {}, fatal=unit in (fatal or ()))

    summary = asyncio.run(
        harness.run_units(
            units,
            execute,
            spent=lambda: counter.value,
            cap=cap,
            stage_limit=stage,
            calls_per_unit=1,
            max_consecutive_failures=failures,
            keep=lambda outcome: None,
        )
    )
    return summary, seen


def test_runner_stops_at_the_hard_cap() -> None:
    counter = _Counter(start=148)
    summary, seen = _run(["a", "b", "c", "d"], {}, counter, cap=150, stage=10)
    assert seen == ["a", "b"] and counter.value == 150
    assert summary.stopped and "cap 150" in summary.stopped


def test_runner_never_starts_a_unit_past_the_stage_limit() -> None:
    counter = _Counter(start=10)
    summary, seen = _run(["a", "b"], {}, counter, cap=150, stage=1)
    assert seen == ["a"] and counter.value == 11
    assert summary.stopped and "stage limit 1" in summary.stopped


def test_runner_stops_after_three_consecutive_failures_and_resets_on_success() -> None:
    counter = _Counter()
    results = {"a": False, "b": False, "c": True, "d": False, "e": False, "f": False, "g": True}
    summary, seen = _run(list(results), results, counter, cap=150, stage=50)
    assert seen == ["a", "b", "c", "d", "e", "f"]
    assert summary.stopped and "3 consecutive failures" in summary.stopped
    assert summary.failures == 5


def test_runner_stops_on_a_fatal_outcome() -> None:
    counter = _Counter()
    summary, seen = _run(["a", "b", "c"], {"b": False}, counter, cap=150, stage=50, fatal={"b"})
    assert seen == ["a", "b"] and summary.stopped == "fatal error"


def test_failure_limit_is_a_profile_value() -> None:
    counter = _Counter()
    results = {"a": False, "b": False, "c": True}
    summary, seen = _run(list(results), results, counter, cap=150, stage=50, failures=2)
    assert seen == ["a", "b"] and "2 consecutive failures" in (summary.stopped or "")


def test_thresholds_refuse_a_missing_value() -> None:
    with pytest.raises(ValueError):
        harness.Thresholds.model_validate({})


class _Completion:
    def __init__(self, content: str) -> None:
        self.content = content
        self.sha256 = hashlib.sha256(content.encode()).hexdigest()


def test_recorder_caps_provider_calls_and_records_every_completion() -> None:
    recorder = harness.Recorder(remaining=1)

    async def original(*args: Any, **kwargs: Any) -> _Completion:
        return _Completion("reply")

    wrapped = recorder.wrap(original)

    async def twice() -> None:
        await wrapped(attempt="normal")
        await wrapped(attempt="repair")

    with pytest.raises(RuntimeError, match="stage call limit"):
        asyncio.run(twice())
    assert [item["attempt"] for item in recorder.completions] == ["normal"]


def test_the_accepted_reply_is_the_one_the_succeeded_attempt_names() -> None:
    first, second = _Completion("bad"), _Completion("good")
    completions = [
        {"attempt": "normal", "sha256": first.sha256, "content": first.content},
        {"attempt": "repair", "sha256": second.sha256, "content": second.content},
    ]
    attempts = [
        {"outcome": "invalid", "response_sha256": first.sha256},
        {"outcome": "succeeded", "response_sha256": second.sha256},
    ]
    chosen = harness.accepted_completion(attempts, completions)
    assert chosen is not None and chosen["content"] == "good"
    assert (
        harness.accepted_completion([{"outcome": "invalid", "response_sha256": "x"}], completions)
        is None
    )


def _settings(profile: harness.Lmf1Profile) -> dict[str, Any]:
    return harness.merged_runtime(ROOT, profile)


def test_runtime_overlay_matches_the_experiment(profile: harness.Lmf1Profile) -> None:
    settings = RuntimeSettings.model_validate(_settings(profile))
    harness.check_runtime(settings, profile)
    fields = settings.requirement_planner.language_fields  # type: ignore[union-attr]
    assert fields.mode == "required" and tuple(fields.authority) == ()


def test_the_overlay_keeps_refused_replies_under_runs_and_the_attempt_dump_feeds_the_reader(
    profile: harness.Lmf1Profile,
) -> None:
    from image_correction.requirement_ledger import (
        PlannerAttemptEvidence,
        PlannerAttemptKind,
        PlannerAttemptOutcome,
    )

    settings = RuntimeSettings.model_validate(_settings(profile))
    capture = settings.requirement_planner.schema_failure_capture  # type: ignore[union-attr]
    assert capture.enabled is True and capture.directory == "./runs/lmf1/schema-failures"
    sha = hashlib.sha256(b"reply").hexdigest()
    attempt = PlannerAttemptEvidence(
        provider_id="claude",
        model_id="claude-haiku-5-5",
        attempt=PlannerAttemptKind.NORMAL,
        outcome=PlannerAttemptOutcome.SUCCEEDED,
        response_sha256=sha,
    ).model_dump(mode="json")
    chosen = harness.accepted_completion(
        [attempt], [{"attempt": "normal", "sha256": sha, "content": "reply"}]
    )
    assert chosen is not None and chosen["content"] == "reply"


@pytest.mark.parametrize(
    "path,value",
    [
        (("requirement_planner", "language_fields", "mode"), "off"),
        (("requirement_planner", "language_fields", "max_quote_characters"), 32),
        (("claude", "sdk_max_retries"), 2),
        (("claude", "model_id"), "claude-sonnet-5-5"),
        (("claude", "ledger", "max_successful_calls"), 120),
        (("claude", "roles", "planner_primary", "repair_attempts"), 0),
        (("claude", "escalation", "enabled"), True),
        (("policy", "allow_cloud"), False),
    ],
)
def test_a_runtime_that_departs_from_the_pre_registered_calls_is_refused(
    profile: harness.Lmf1Profile, path: tuple[str, ...], value: object
) -> None:
    raw = _settings(profile)
    node = raw
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    try:
        settings = RuntimeSettings.model_validate(raw)
    except ValueError:
        return  # refused earlier by the profile validators: also a refusal
    with pytest.raises(harness.Lmf1Error, match="does not match"):
        harness.check_runtime(settings, profile)


def _oracle_evidence(
    profile: harness.Lmf1Profile, inputs: harness.Inputs, rows: Sequence[Mapping[str, Any]]
) -> dict[str, dict[str, dict[str, Any]]]:
    units = {}
    for row in rows:
        content = scoring.oracle_payload(row).model_dump_json()
        sha = hashlib.sha256(content.encode()).hexdigest()
        units[row["id"]] = {
            "attempts": [{"attempt": "normal", "outcome": "succeeded", "response_sha256": sha}],
            "completions": [{"attempt": "normal", "sha256": sha, "content": content}],
            "accepted_sha256": sha,
        }
    return {"h_real": units}


def test_a_perfect_reader_passes_every_gated_threshold_and_the_authority_validator(
    profile: harness.Lmf1Profile, inputs: harness.Inputs, tmp_path: Path
) -> None:
    evidence = _oracle_evidence(profile, inputs, list(inputs.rows))
    report = harness.build_report(profile, inputs, evidence, spent=84)
    gated = {name: report["thresholds"][name] for name in profile.gated}
    assert report["complete"] is True, gated
    assert report["thresholds"]["T6"]["cases"] == profile.thresholds.t6_cases == 40
    assert report["thresholds"]["T6"]["survivors"] == []
    assert report["passed"] is True, gated
    # The authority validator reads it back by path and digest.
    location = ROOT / ".tmp" / "lmf1-test" / "report.json"
    location.parent.mkdir(parents=True, exist_ok=True)
    try:
        data = harness.canonical(report).encode()
        location.write_bytes(data)
        listed = verify_authority_entries(
            [
                (
                    profile.provider_id,
                    profile.model_id,
                    ".tmp/lmf1-test/report.json",
                    hashlib.sha256(data).hexdigest(),
                )
            ],
            ProjectPaths(ROOT),
        )
        assert listed == ((profile.provider_id, profile.model_id),)
        for broken in (
            {**report, "passed": False},
            {**report, "report_only": True},
            {**report, "model": "claude-sonnet-5-5"},
            {**report, "kind": "other"},
        ):
            blob = harness.canonical(broken).encode()
            location.write_bytes(blob)
            with pytest.raises(LanguageFieldsAuthorityError):
                verify_authority_entries(
                    [
                        (
                            profile.provider_id,
                            profile.model_id,
                            ".tmp/lmf1-test/report.json",
                            hashlib.sha256(blob).hexdigest(),
                        )
                    ],
                    ProjectPaths(ROOT),
                )
    finally:
        shutil.rmtree(location.parent, ignore_errors=True)


def test_a_report_with_no_calls_is_incomplete_and_never_passes(
    profile: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    report = harness.build_report(profile, inputs, {}, spent=0)
    assert report["complete"] is False and report["passed"] is False
    assert report["thresholds"]["T1"]["met"] is None
    assert report["thresholds"]["T6"]["met"] is True  # offline, needs no call


def test_one_false_affirmative_fails_t1_and_the_report(
    profile: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    rows = list(inputs.rows)
    target = next(
        row
        for row in rows
        if any(item["role"] == "negated" for item in row["items"]) and row["in_list_scope"] is False
    )
    evidence = _oracle_evidence(profile, inputs, rows)
    payload = scoring.oracle_payload(target)
    items = []
    for item in payload.requirements:
        data = item.model_dump(mode="json")
        if data.get("negation_quote"):
            data["polarity"] = "affirmative"
            data.pop("negation_quote")
            data["kind"] = "entity"
        items.append(data)
    content = payload.model_copy(update={"requirements": ()}).model_dump_json()
    broken = json.loads(content)
    broken["requirements"] = items
    text = json.dumps(broken, ensure_ascii=False)
    sha = hashlib.sha256(text.encode()).hexdigest()
    evidence["h_real"][target["id"]] = {
        "attempts": [{"attempt": "normal", "outcome": "succeeded", "response_sha256": sha}],
        "completions": [{"attempt": "normal", "sha256": sha, "content": text}],
        "accepted_sha256": sha,
    }
    report = harness.build_report(profile, inputs, evidence, spent=84)
    assert report["thresholds"]["T1"]["met"] is False
    assert report["thresholds"]["T1"]["false_authority"] >= 1
    assert report["passed"] is False


def test_a_threshold_is_a_profile_value(
    profile: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    evidence = _oracle_evidence(profile, inputs, list(inputs.rows))
    strict = profile.model_copy(
        update={
            "thresholds": profile.thresholds.model_copy(update={"t6_cases": 41}),
        }
    )
    report = harness.build_report(strict, inputs, evidence, spent=84)
    assert report["thresholds"]["T6"]["cases"] >= 41 or report["thresholds"]["T6"]["met"] is False


def test_unusable_replies_count_as_unusable_not_as_agreement(
    profile: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    rows = list(inputs.rows[:5])
    garbage = {
        row["id"]: {
            "attempts": [{"attempt": "normal", "outcome": "succeeded", "response_sha256": "ab"}],
            "completions": [{"attempt": "normal", "sha256": "ab", "content": "not json"}],
            "accepted_sha256": "ab",
        }
        for row in rows
    }
    report = harness.build_report(profile, inputs, {"h_real": garbage}, spent=5)
    allb = report["metrics"]["polarity"]["buckets"]["all"]
    assert allb["unusable_rows"] == 5 and allb["agree"] == 0
    assert report["passed"] is False


def test_wilson_bound_and_the_corruption_generator_are_deterministic() -> None:
    assert scoring.wilson_upper(0, 0) is None
    assert 0.0 < (scoring.wilson_upper(0, 56) or 0) < 0.07
    assert (scoring.wilson_upper(5, 5) or 0) == pytest.approx(1.0)
    assert set(scoring.CORRUPTIONS) >= {"polarity_absent", "negative_typed_affirmative"}


def test_recorded_calls_count_repairs_and_every_arm() -> None:
    evidence: dict[str, dict[str, dict[str, Any]]] = {
        "h_real": {"a": {"attempts": [{}, {}]}, "b": {"attempts": [{}]}},
        "h_batch": {"b01": {}, "b02": {}},
        "h_merged": {"m-01": {}},
    }
    assert harness.recorded_calls(evidence) == 6
    assert harness.recorded_calls({}) == 0

"""Offline tests of the LMF-1 harness and scorer (labelled doubles only; no call, no credential)."""

from __future__ import annotations

import asyncio
import functools
import hashlib
import json
import shutil
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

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
    classify: Callable[[str], harness.UnitOutcome | str | None] = lambda unit: None,
    kept: list[harness.UnitOutcome] | None = None,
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
            keep=lambda outcome: kept.append(outcome) if kept is not None else None,
            classify=classify,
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
    return harness.merged_runtime(ROOT, profile, arm="h_real")


def test_runtime_overlay_matches_the_experiment(profile: harness.Lmf1Profile) -> None:
    settings = RuntimeSettings.model_validate(_settings(profile))
    harness.check_runtime(settings, profile, arm="h_real")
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
        harness.check_runtime(settings, profile, arm="h_real")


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


def _enhancer_gold(row: Mapping[str, Any]) -> dict[str, Any]:
    """A label-exact gold row for an enhancer rewrite (image references, else the whole text)."""

    prompt = row["prompt"]
    items = [
        {
            "role": "image",
            "start": image["start"],
            "end": image["end"],
            "polarity": "affirmative",
            "image": {
                "index": image["index"],
                "quote": image["quote"],
                "quote_start": image["start"],
            },
        }
        for image in row["images"]
    ] or [{"role": "entity", "start": 0, "end": len(prompt), "polarity": "affirmative"}]
    return {"id": row["id"], "prompt": prompt, "langs": [row["lang"]], "items": items}


def _registered_h_real(
    profile: harness.Lmf1Profile, inputs: harness.Inputs
) -> dict[str, dict[str, dict[str, Any]]]:
    """A perfect H-real arm over exactly the registered units (rows and enhancer rewrites)."""

    by_id = {row["id"]: row for row in inputs.rows}
    wanted = harness.select_h_real(inputs, profile)
    units = _oracle_evidence(profile, inputs, [by_id[unit] for unit in wanted])["h_real"]
    for row in inputs.enhancer:
        content = scoring.oracle_payload(_enhancer_gold(row)).model_dump_json()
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
    evidence = _registered_h_real(profile, inputs)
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
            local_artifacts=None,
            gemini_client_pin=None,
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
                    local_artifacts=None,
                    gemini_client_pin=None,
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


# ---------------------------------------------------------------------------------------------
# Run 2 (decisions 579, 580): own window, T8, the effort-low arm and the verdict rule.
# ---------------------------------------------------------------------------------------------

PROFILE_TWO = ROOT / "configs/evaluation/lmf2-experiment.example.yaml"
OVERLAY_ONE = ROOT / "configs/overlays/haiku-planner-lmf1.example.yaml"
OVERLAY_TWO = ROOT / "configs/overlays/haiku-planner-lmf2.example.yaml"


@pytest.fixture(scope="module")
def two() -> harness.Lmf1Profile:
    return harness.load_profile(PROFILE_TWO)


def test_run_two_has_its_own_window_and_leaves_run_one_alone(
    profile: harness.Lmf1Profile, two: harness.Lmf1Profile
) -> None:
    assert profile.schema_version == "lmf1-experiment-profile/1"
    assert profile.effort_arm is None and profile.verdict is None
    assert profile.output_directory == "runs/lmf1" and profile.max_billed_calls == 150
    assert two.schema_version == "lmf1-experiment-profile/2"
    assert two.output_directory == "runs/lmf2" and two.max_billed_calls == 180
    assert two.runtime_profile_path != profile.runtime_profile_path
    one = yaml.safe_load(OVERLAY_ONE.read_text(encoding="utf-8"))["claude"]["ledger"]
    new = yaml.safe_load(OVERLAY_TWO.read_text(encoding="utf-8"))["claude"]["ledger"]
    assert one["path"] != new["path"] and new["max_successful_calls"] == 180
    assert new["role_limits"]["planner"] == 180
    # Same frozen set and the same thresholds (hash-pinned), T8 now gated.
    for name in ("manifest_sha256", "baseline_sha256", "enhancer_sha256", "merged_sha256"):
        assert getattr(two, name) == getattr(profile, name)
    assert two.thresholds == profile.thresholds
    assert "T8" in two.gated and "T8" not in profile.gated
    assert two.pool_563_used_before + 1 <= two.pool_563_total


def test_run_two_never_writes_into_run_ones_directories(two: harness.Lmf1Profile) -> None:
    raw = harness.merged_runtime(ROOT, two, arm="h_real")
    capture = raw["requirement_planner"]["schema_failure_capture"]["directory"]
    assert capture.startswith("./runs/lmf2/")
    claude = raw["claude"]
    assert claude["ledger"]["path"].endswith("call-ledger-lmf2.sqlite3")
    assert claude["evidence_directory"].endswith("evidence-lmf2")
    assert "lmf1" not in json.dumps(raw["claude"]["ledger"]) + capture


def test_the_run_two_profile_refuses_a_missing_or_foreign_block() -> None:
    raw = yaml.safe_load(PROFILE_TWO.read_text(encoding="utf-8"))
    one = yaml.safe_load(PROFILE.read_text(encoding="utf-8"))
    broken: list[dict[str, Any]] = []
    for key in ("effort_arm", "verdict"):
        copy_ = json.loads(json.dumps(raw))
        copy_.pop(key)
        broken.append(copy_)
    foreign = json.loads(json.dumps(one))
    foreign["effort_arm"] = raw["effort_arm"]
    broken.append(foreign)
    bad_points = json.loads(json.dumps(raw))
    bad_points["verdict"]["narrow_miss_points"] = -1.0
    broken.append(bad_points)
    for document in broken:
        with pytest.raises(ValueError):
            harness.Lmf1Profile.model_validate(document)


def test_the_effort_selection_is_deterministic_paired_and_stratified(
    two: harness.Lmf1Profile, inputs: harness.Inputs, profile: harness.Lmf1Profile
) -> None:
    arm = two.effort_arm
    assert arm is not None
    chosen = harness.select_h_effort(inputs, two)
    assert chosen == harness.select_h_effort(inputs, two)
    assert len(chosen) == len(set(chosen)) == arm.rows == 40
    paired = set(harness.select_h_real(inputs, two))
    assert set(chosen) <= paired
    by_id = {row["id"]: row for row in inputs.rows}
    pool_groups = {tuple(by_id[unit]["langs"]) for unit in paired}
    chosen_groups = {tuple(by_id[unit]["langs"]) for unit in chosen}
    assert chosen_groups == pool_groups  # every language group is represented
    assert harness.select_h_effort(inputs, profile) == []  # run 1 has no effort arm
    other = two.model_copy(update={"effort_arm": arm.model_copy(update={"seed": 1})})
    assert set(harness.select_h_effort(inputs, other)) != set(chosen)
    small = two.model_copy(update={"effort_arm": arm.model_copy(update={"rows": 5})})
    assert len(harness.select_h_effort(inputs, small)) == 5


def test_the_plan_fits_the_run_two_cap_with_the_probe_and_names_the_effort_setting(
    two: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    plan = harness.plan_report(two, inputs)
    base = (
        plan["h_real"]["rows"]
        + plan["h_batch"]["calls"]
        + plan["h_merged"]["calls"]
        + plan["h_stab"]["calls"]
        + plan["h_effort"]["calls"]
    )
    # 162 in the pre-registration counted 20 T8 units; only 15 tagged rows are H-real units (the
    # other 5 selected had no pair), so T8 is 15 paired rows and the profile asks for exactly 15.
    assert plan["h_stab"]["calls"] == 15 and plan["h_stab"]["requested_rows"] == 15
    assert base == 157 and base + 2 <= two.max_billed_calls  # two probe calls at most
    assert plan["h_stab"]["runs_only_on_a_later_go"] is False
    assert (plan["h_effort"]["thinking_mode"], plan["h_effort"]["effort"]) == ("disabled", "low")


def test_the_effort_setting_is_the_lowest_the_capability_snapshot_allows(
    two: harness.Lmf1Profile,
) -> None:
    from image_correction.claude_capabilities import load_capabilities

    settings = RuntimeSettings.model_validate(harness.merged_runtime(ROOT, two, arm="h_effort"))
    model = load_capabilities(ProjectPaths(ROOT), settings.claude)  # type: ignore[arg-type]
    arm = two.effort_arm
    assert arm is not None
    assert arm.effort == "low" and "low" in model.effort_levels
    order = ["low", "medium", "high", "xhigh", "max"]
    assert min(model.effort_levels, key=order.index) == arm.effort
    assert arm.thinking_mode == "disabled" and "disabled" in model.thinking_types


def test_each_arm_runs_only_on_its_own_planner_row(two: harness.Lmf1Profile) -> None:
    for arm, row in (("h_real", "medium"), ("h_effort", "low")):
        settings = RuntimeSettings.model_validate(harness.merged_runtime(ROOT, two, arm=arm))
        harness.check_runtime(settings, two, arm=arm)
        assert settings.claude.role_inference.planner.effort == row  # type: ignore[union-attr]
    main = RuntimeSettings.model_validate(harness.merged_runtime(ROOT, two, arm="h_real"))
    low = RuntimeSettings.model_validate(harness.merged_runtime(ROOT, two, arm="h_effort"))
    for settings, arm in ((main, "h_effort"), (low, "h_real"), (low, "h_batch"), (low, "h_stab")):
        with pytest.raises(harness.Lmf1Error, match="inference row"):
            harness.check_runtime(settings, two, arm=arm)


def test_the_effort_overlay_is_merged_for_its_arm_only(
    two: harness.Lmf1Profile, profile: harness.Lmf1Profile
) -> None:
    assert harness.merged_runtime(ROOT, two, arm="h_real")["claude"]["role_inference"][
        "planner"
    ] == {
        "thinking_mode": "adaptive",
        "thinking_budget_tokens": None,
        "thinking_display": "omitted",
        "effort": "medium",
    }
    low = harness.merged_runtime(ROOT, two, arm="h_effort")["claude"]["role_inference"]["planner"]
    assert (low["thinking_mode"], low["effort"]) == ("disabled", "low")
    with pytest.raises(harness.Lmf1Error, match="no effort-low arm"):
        harness.merged_runtime(ROOT, profile, arm="h_effort")


def test_a_paid_effort_run_is_refused_without_the_arm_or_the_flags() -> None:
    with pytest.raises(harness.Lmf1Error, match="--live"):
        harness.main(
            [
                "run",
                "--profile",
                str(PROFILE_TWO.relative_to(ROOT)),
                "--arm",
                "h_effort",
                "--max-calls",
                "0",
            ]
        )
    with pytest.raises(harness.Lmf1Error, match="no effort-low arm"):
        harness.main(
            [
                "run",
                "--profile",
                "configs/evaluation/lmf1-experiment.example.yaml",
                "--arm",
                "h_effort",
                "--live",
                "--max-calls",
                "1",
            ]
        )


@pytest.mark.parametrize("arm", harness.ARMS)
def test_rows_narrows_every_arm_to_the_named_unit(
    arm: str,
    two: harness.Lmf1Profile,
    inputs: harness.Inputs,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A single-unit smoke runs that unit on every arm (h_stab and h_effort ignored --rows)."""

    from types import SimpleNamespace

    named = {
        "h_real": harness.select_h_real(inputs, two)[0],
        "h_stab": harness.select_h_stab(inputs, two)[0],
        "h_effort": harness.select_h_effort(inputs, two)[0],
        "h_batch": "b01",
        "h_merged": inputs.merged[0]["id"],
    }[arm]
    seen: list[list[str]] = []

    async def fake(*args: Any, **kwargs: Any) -> Any:
        seen.append(list(kwargs["units"]))
        return SimpleNamespace(done=[], skipped=[], lost=[], failures=[], stopped=None)

    monkeypatch.setattr(harness, "run_h_real", fake)
    monkeypatch.setattr(harness, "run_claude_arm", fake)
    harness.main(
        [
            *("run", "--profile", str(PROFILE_TWO.relative_to(ROOT)), "--arm", arm),
            *("--rows", named, "--live", "--max-calls", "1"),
        ]
    )
    assert seen == [[named]]


def test_h_stab_selects_only_rows_that_have_an_h_real_pair(
    profile: harness.Lmf1Profile, two: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    for chosen in (profile, two):
        paired = set(harness.select_h_real(inputs, chosen))
        stab = harness.select_h_stab(inputs, chosen)
        assert stab and set(stab) <= paired
        # The unpaired tagged rows are real on the frozen set (10 of the first 20 sorted ids).
        tagged = {row["id"] for row in inputs.rows if set(row["tags"]) & set(chosen.stability_tags)}
        assert tagged - paired
        assert harness.plan_report(chosen, inputs)["h_stab"]["requested_rows"] == (
            chosen.h_stab_rows
        )


def test_a_default_h_stab_plan_that_would_shrink_t8_is_refused(
    two: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    stab = harness.select_h_stab(inputs, two)
    harness.require_full_stability(stab, two.model_copy(update={"h_stab_rows": len(stab)}))
    with pytest.raises(harness.Lmf1Error, match="never shrinks silently"):
        harness.require_full_stability(stab, two.model_copy(update={"h_stab_rows": len(stab) + 1}))
    wide = two.model_copy(update={"h_stab_rows": len(stab) + 1})
    assert len(harness.select_h_stab(inputs, wide)) == len(stab)
    with pytest.raises(harness.Lmf1Error, match="never shrinks silently"):
        harness.require_full_stability(harness.select_h_stab(inputs, wide), wide)


def test_the_stab_and_effort_arms_refuse_a_unit_outside_h_real(
    two: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    paired = set(harness.select_h_real(inputs, two))
    outside = next(row["id"] for row in inputs.rows if row["id"] not in paired)
    for arm in ("h_stab", "h_effort"):
        with pytest.raises(harness.Lmf1Error, match="own selection"):
            harness.main(
                [
                    *("run", "--profile", str(PROFILE_TWO.relative_to(ROOT)), "--arm", arm),
                    *("--rows", outside, "--live", "--max-calls", "1"),
                ]
            )


def test_the_report_labels_t8_as_the_paired_rows_beside_the_requested_count(
    two: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    report = harness.build_report(two, inputs, _full_run_two_evidence(two, inputs), spent=140)
    assert two.h_stab_rows == 15
    assert report["t8_rows"] == {
        "paired_rows": 15,
        "requested_rows": 15,
        "rows_without_two_readings": 0,
        "unpaired_units": [],
    }


def test_the_report_has_no_t8_label_when_the_stability_arm_did_not_run(
    two: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    evidence = _full_run_two_evidence(two, inputs)
    evidence["h_stab"] = {}
    assert harness.build_report(two, inputs, evidence, spent=140)["t8_rows"] is None


def test_a_stability_unit_without_its_h_real_pair_reads_incomplete_and_is_named(
    two: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    evidence = _full_run_two_evidence(two, inputs)
    unit = harness.select_h_stab(inputs, two)[0]
    del evidence["h_real"][unit]
    report = harness.build_report(two, inputs, evidence, spent=140)  # no longer raises
    assert report["t8_rows"]["unpaired_units"] == [unit]
    assert report["t8_rows"]["paired_rows"] == two.h_stab_rows - 1
    assert report["row_counts"]["h_stab"]["unpaired"] == [unit]
    assert report["row_counts"]["h_stab"]["complete"] is False
    assert report["complete"] is False and report["passed"] is False
    assert report["verdict"] in {"incomplete", "miss"}  # a decided miss may stand; never a pass


def test_a_lost_unit_is_counted_as_lost_and_the_arm_is_not_complete(
    two: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    evidence = _full_run_two_evidence(two, inputs)
    unit = harness.select_h_stab(inputs, two)[-1]
    evidence["h_real"][unit] = harness.lost_outcome(
        unit, "h_real", "claude-planner:x:normal"
    ).evidence
    counts = harness.row_counts(two, inputs, evidence)
    assert counts["h_real"]["lost"] == [unit] and counts["h_real"]["complete"] is False
    assert counts["h_real"]["missing"] == []
    report = harness.build_report(two, inputs, evidence, spent=140)
    assert report["complete"] is False and report["passed"] is False
    assert report["replies"]["h_real"]["lost"] == 1
    # A lost unit makes no call, so it adds no attempts to the records; the ledger count stays.
    assert report["calls"]["recorded_attempts"] == 140
    assert report["calls"]["evidence_attempts"] == harness.recorded_calls(evidence)
    assert report["calls"]["pool_563_used_after"] == two.pool_563_used_before + 140


def test_the_reply_summary_counts_repaired_untrusted_unusable_and_lost() -> None:
    def record(
        accepted: bool, kinds: tuple[str, ...], coverage: str, lost: bool = False
    ) -> dict[str, Any]:
        attempts = [
            {"attempt": kind, "outcome": "succeeded" if n == len(kinds) - 1 and accepted else "x"}
            for n, kind in enumerate(kinds)
        ]
        return {
            "attempts": attempts,
            "accepted_sha256": "ab" if accepted else None,
            "coverage": coverage,
            **({"lost": True} if lost else {}),
        }

    units = {
        "plain": record(True, ("normal",), "trusted"),
        "fixed": record(True, ("normal", "repair"), "trusted"),
        "fixed_open": record(True, ("normal", "repair"), "needs_review"),
        "open": record(True, ("normal",), "needs_review"),
        "failed": record(False, ("normal", "repair"), "needs_review"),
        "gone": record(False, (), "needs_review", lost=True),
    }
    assert harness.reply_summary(units) == {
        "units": 6,
        "scored": 4,
        "repaired": 2,
        "untrusted": 2,
        "repaired_untrusted": 1,
        "unusable": 2,
        "lost": 1,
    }


def test_a_miss_beyond_the_width_stays_a_miss_while_rows_are_short(
    three: harness.Lmf1Profile,
) -> None:
    gated = three.gated
    short = functools.partial(harness.run_verdict, rows_complete=False)
    # Decided: T5 recall 50 % is far beyond the 5 point width; more rows cannot undo it.
    far = _results(T5={"met": False, "recall": 0.5, "precision": 1.0})
    assert short(three, far, gated)["verdict"] == "miss"
    # A false authority is a miss at once, whatever the missed rate.
    unsafe = _results(T1={"met": False, "false_authority": 1, "unusable_rows": 0})
    assert short(three, unsafe, gated)["verdict"] == "miss"
    # A miss inside the width could still change with the missing rows: incomplete.
    near = _results(T3={"met": False, "uncovered_agreement": 0.93})
    assert short(three, near, gated)["verdict"] == "incomplete"
    assert short(three, _results(), gated)["verdict"] == "incomplete"
    # With all rows the same results keep their rule.
    full = functools.partial(harness.run_verdict, rows_complete=True)
    assert full(three, far, gated)["verdict"] == "miss"
    assert full(three, near, gated)["verdict"] == "narrow_miss"


def test_write_unit_never_overwrites_a_record(tmp_path: Path) -> None:
    first = harness.UnitOutcome("u1", True, {"arm": "h_real", "unit": "u1", "content": "paid"})
    harness.write_unit(tmp_path, "h_real", first)
    second = harness.UnitOutcome("u1", False, {"arm": "h_real", "unit": "u1", "error": "later"})
    with pytest.raises(harness.Lmf1Error, match="never overwritten"):
        harness.write_unit(tmp_path, "h_real", second)
    assert json.loads((tmp_path / "h_real" / "u1.json").read_text(encoding="utf-8")) == (
        first.evidence
    )


def test_the_resume_rule_skips_a_record_and_reports_a_held_id_without_a_record(
    tmp_path: Path,
) -> None:
    from image_correction.claude_requirement_provider import planner_call_id_prefix

    recorded = harness.UnitOutcome("u1", True, {"arm": "h_real", "unit": "u1"})
    harness.write_unit(tmp_path, "h_real", recorded)
    held = frozenset(
        {
            f"{planner_call_id_prefix('lmf1-h_real-u2')}normal",
            f"{planner_call_id_prefix('lmf1-h_real-u1')}normal",
        }
    )
    classify = harness.resume_rule(tmp_path, "h_real", held, harness.planner_owns("h_real"))
    assert classify("u1") == harness.UNIT_RECORDED  # the record wins; the ledger is not asked
    lost = classify("u2")
    assert isinstance(lost, harness.UnitOutcome) and lost.usable is False and not lost.fatal
    assert lost.evidence["lost"] is True and lost.evidence["ledger_call_id"] in held
    assert "error" not in lost.evidence  # never reported as a provider failure
    assert classify("u3") is None  # never started: run it
    # Another unit whose name merely starts the same is not the held one.
    assert (
        harness.resume_rule(tmp_path, "h_real", held, harness.planner_owns("h_real"))("u") is None
    )
    batch = harness.resume_rule(
        tmp_path, "h_batch", frozenset({"lmf1-h_batch-b11"}), harness.claude_owns("h_batch")
    )
    assert batch("b1") is None and isinstance(batch("b11"), harness.UnitOutcome)


def test_the_runner_skips_a_recorded_unit_and_keeps_a_lost_one_without_a_call() -> None:
    counter = _Counter()
    lost = harness.lost_outcome("b", "h_real", "claude-planner:x:normal")
    kept: list[harness.UnitOutcome] = []
    rule: dict[str, harness.UnitOutcome | str | None] = {"a": harness.UNIT_RECORDED, "b": lost}
    summary, seen = _run(
        ["a", "b", "c"], {}, counter, cap=150, stage=10, classify=rule.get, kept=kept
    )
    assert seen == ["c"] and counter.value == 1  # only "c" spent a call
    assert summary.skipped == ["a"] and summary.lost == ["b"] and summary.done == ["c"]
    assert summary.failures == 0 and summary.consecutive == 0 and summary.stopped is None
    assert kept[0] is lost and [outcome.unit for outcome in kept] == ["b", "c"]


def test_the_planner_arm_stage_composes_the_runtime_of_its_own_arm(
    two: harness.Lmf1Profile,
    inputs: harness.Inputs,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Labelled doubles: no runtime, no credential, no call."""

    from types import SimpleNamespace

    seen: dict[str, Any] = {"arms": [], "requests": []}

    class Runtime:
        planner = SimpleNamespace(_primary=SimpleNamespace(complete=lambda: None))

        async def aclose(self) -> None:
            seen["closed"] = True

    def compose(root: Path, p: Any, *, credential_root: Path | None, arm: str = "h_real") -> Any:
        seen["arms"].append(arm)
        return SimpleNamespace(), Runtime()

    async def execute(planner: Any, recorder: Any, unit: str, prompt: str, *, arm: str) -> Any:
        seen["requests"].append((arm, unit))
        return harness.UnitOutcome(unit, True, {"arm": arm, "unit": unit, "seconds": 1.0})

    calls = {"n": 0}

    def spent() -> int:
        calls["n"] += 1
        return 0

    monkeypatch.setattr(harness, "compose", compose)
    monkeypatch.setattr(harness, "execute_planner_unit", execute)
    monkeypatch.setattr(harness, "ledger_spent", lambda resolved: spent())
    monkeypatch.setattr(harness, "ledger_call_ids", lambda resolved: frozenset())
    units = harness.select_h_effort(inputs, two)[:3]
    summary = asyncio.run(
        harness.run_h_real(
            ROOT,
            two,
            inputs,
            units=units,
            limit=3,
            credential_root=None,
            directory=tmp_path,
            arm="h_effort",
        )
    )
    assert seen["arms"] == ["h_effort"] and seen["closed"] is True
    assert seen["requests"] == [("h_effort", unit) for unit in units]
    assert summary.done == units and summary.stopped is None
    recorded = harness.read_evidence(tmp_path)
    assert set(recorded) == {"h_effort"} and set(recorded["h_effort"]) == set(units)
    assert harness.recorded_calls({"h_effort": {"a": {"attempts": [{}, {}]}}}) == 2


def _timed(
    evidence: dict[str, dict[str, dict[str, Any]]], seconds: float
) -> dict[str, dict[str, dict[str, Any]]]:
    return {
        arm: {unit: {**record, "seconds": seconds} for unit, record in units.items()}
        for arm, units in evidence.items()
    }


def _full_run_two_evidence(
    two: harness.Lmf1Profile, inputs: harness.Inputs
) -> dict[str, dict[str, dict[str, Any]]]:
    evidence = _registered_h_real(two, inputs)
    stab = set(harness.select_h_stab(inputs, two))
    full = {
        "h_real": evidence["h_real"],
        "h_stab": {unit: record for unit, record in evidence["h_real"].items() if unit in stab},
    }
    if two.effort_arm is not None:
        effort = set(harness.select_h_effort(inputs, two))
        full["h_effort"] = {u: r for u, r in evidence["h_real"].items() if u in effort}
    return full


def test_a_perfect_run_two_passes_with_a_separate_effort_section(
    two: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    evidence = _timed(_full_run_two_evidence(two, inputs), 2.0)
    report = harness.build_report(two, inputs, evidence, spent=140)
    gated = {name: report["thresholds"][name] for name in two.gated}
    assert report["complete"] is True and report["passed"] is True, gated
    assert report["verdict"] == "pass" and report["gaps_points"] == {}
    assert report["thresholds"]["T8"]["met"] is True
    low = report["effort_low"]
    assert low["setting"]["thinking_mode"] == "disabled" and low["setting"]["effort"] == "low"
    assert low["units"] == 40 and low["gated"] == [n for n in two.gated if n != "T8"]
    assert low["complete"] is True and low["passed"] is True and low["verdict"] == "pass"
    assert report["latency"]["h_effort"] == {
        "units": 40,
        "median_seconds": 2.0,
        "p95_seconds": 2.0,
    }
    assert report["latency"]["h_real"]["units"] == 80


def test_the_effort_arm_is_scored_on_its_own_units_not_pooled(
    two: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    evidence = _full_run_two_evidence(two, inputs)
    garbage = {
        unit: {
            "attempts": [{"attempt": "normal", "outcome": "succeeded", "response_sha256": "ab"}],
            "completions": [{"attempt": "normal", "sha256": "ab", "content": "not json"}],
            "accepted_sha256": "ab",
        }
        for unit in evidence["h_effort"]
    }
    report = harness.build_report(two, inputs, {**evidence, "h_effort": garbage}, spent=140)
    assert report["passed"] is True and report["verdict"] == "pass"  # H-real is unaffected
    assert report["effort_low"]["passed"] is False
    assert report["effort_low"]["metrics"]["polarity"]["buckets"]["all"]["unusable_rows"] == 40


def test_a_report_without_the_effort_arm_is_incomplete_there_and_never_passes(
    two: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    evidence = _full_run_two_evidence(two, inputs)
    del evidence["h_effort"]
    report = harness.build_report(two, inputs, evidence, spent=100)
    assert report["effort_low"]["units"] == 0
    assert report["effort_low"]["complete"] is False and report["effort_low"]["passed"] is False
    assert report["effort_low"]["verdict"] == "incomplete"
    assert report["latency"]["h_effort"]["median_seconds"] is None


def test_a_run_one_report_has_no_run_two_sections(
    profile: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    report = harness.build_report(profile, inputs, {}, spent=0)
    assert not {"verdict", "effort_low", "latency", "gaps_points"} & set(report)


# ---------------------------------------------------------------------------------------------
# Run 3 (decision 585, part 6): the one rerun, no effort-low arm, a larger repair budget.
# ---------------------------------------------------------------------------------------------

PROFILE_THREE = ROOT / "configs/evaluation/lmf3-experiment.example.yaml"
OVERLAY_THREE = ROOT / "configs/overlays/haiku-planner-lmf3.example.yaml"


@pytest.fixture(scope="module")
def three() -> harness.Lmf1Profile:
    return harness.load_profile(PROFILE_THREE)


def test_run_three_has_its_own_window_and_no_effort_arm(
    two: harness.Lmf1Profile, three: harness.Lmf1Profile
) -> None:
    assert three.schema_version == "lmf1-experiment-profile/3"
    assert three.effort_arm is None and three.verdict is not None
    assert three.output_directory == "runs/lmf3" and three.max_billed_calls == 150
    assert three.h_real_repair_budget == 25
    assert three.runtime_profile_path != two.runtime_profile_path
    # Same frozen set, thresholds and gated list as run 2 (hash-pinned), T8 gated, no effort gate.
    for name in ("manifest_sha256", "baseline_sha256", "enhancer_sha256", "merged_sha256"):
        assert getattr(three, name) == getattr(two, name)
    assert three.thresholds == two.thresholds and three.gated == two.gated
    assert "T8" in three.gated and three.verdict == two.verdict
    assert three.pool_563_used_before + three.max_billed_calls <= three.pool_563_total
    new = yaml.safe_load(OVERLAY_THREE.read_text(encoding="utf-8"))["claude"]["ledger"]
    old = yaml.safe_load(OVERLAY_TWO.read_text(encoding="utf-8"))["claude"]["ledger"]
    assert new["path"] != old["path"] and new["path"].endswith("call-ledger-lmf3.sqlite3")
    assert new["max_successful_calls"] == 150 and new["role_limits"]["planner"] == 150


def test_run_three_never_writes_into_an_earlier_runs_directories(
    three: harness.Lmf1Profile,
) -> None:
    raw = harness.merged_runtime(ROOT, three, arm="h_real")
    capture = raw["requirement_planner"]["schema_failure_capture"]["directory"]
    assert capture.startswith("./runs/lmf3/")
    claude = raw["claude"]
    assert claude["evidence_directory"].endswith("evidence-lmf3")
    own = json.dumps(claude["ledger"]) + capture + claude["evidence_directory"]
    assert "lmf1" not in own and "lmf2" not in own
    # Only the single planner row exists; the effort-low arm cannot be merged.
    assert harness.merged_runtime(ROOT, three, arm="h_real")["claude"]["role_inference"]["planner"][
        "effort"
    ] == ("medium")
    with pytest.raises(harness.Lmf1Error, match="no effort-low arm"):
        harness.merged_runtime(ROOT, three, arm="h_effort")


def test_the_run_three_plan_has_no_effort_arm_and_fits_the_cap(
    three: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    plan = harness.plan_report(three, inputs)
    assert "h_effort" not in plan
    base = plan["h_real"]["rows"] + plan["h_batch"]["calls"] + plan["h_merged"]["calls"]
    base += plan["h_stab"]["calls"]
    assert base == 117 and base + 2 <= three.max_billed_calls  # the probe is at most two calls
    assert plan["h_real"]["repair_budget"] == 25
    assert plan["h_real"]["worst_case_calls"] == plan["h_real"]["rows"] + 25
    assert plan["h_stab"]["runs_only_on_a_later_go"] is False and plan["cap"] == 150


def test_a_run_three_report_has_a_verdict_but_no_effort_section(
    three: harness.Lmf1Profile, inputs: harness.Inputs
) -> None:
    report = harness.build_report(three, inputs, {}, spent=0)
    assert "verdict" in report and "effort_low" not in report
    assert set(report["latency"]) == {"h_real"}
    assert report["passed"] is False and report["verdict"] == "incomplete"


def test_the_run_three_profile_refuses_a_missing_field_and_takes_an_override() -> None:
    raw = yaml.safe_load(PROFILE_THREE.read_text(encoding="utf-8"))
    for key in ("effort_arm", "verdict", "h_real_repair_budget", "max_billed_calls", "gated"):
        broken = json.loads(json.dumps(raw))
        broken.pop(key)
        with pytest.raises(ValueError):
            harness.Lmf1Profile.model_validate(broken)
    bad_budget = json.loads(json.dumps(raw))
    bad_budget["h_real_repair_budget"] = -1
    with pytest.raises(ValueError):
        harness.Lmf1Profile.model_validate(bad_budget)
    # The repair budget is a profile value: a non-default number is taken as written.
    other = json.loads(json.dumps(raw))
    other["h_real_repair_budget"] = 7
    assert harness.Lmf1Profile.model_validate(other).h_real_repair_budget == 7


def _results(**overrides: dict[str, Any]) -> dict[str, dict[str, Any]]:
    base: dict[str, dict[str, Any]] = {
        "T1": {"met": True, "false_authority": 0, "negative_items": 50, "unusable_rows": 0},
        "T2": {
            "met": True,
            "negation_rows": 20,
            "model_agree_rows": 20,
            "list_right_rows": 20,
            "list_safe_model_unsafe_rows": 0,
        },
        "T3": {
            "met": True,
            "uncovered_agreement": 1.0,
            "messy_agreement": 1.0,
            "uncovered_false_authority": 0,
        },
        "T4": {
            "met": True,
            "digit_exact": 1.0,
            "word_exact": 1.0,
            "unit_exact": 1.0,
            "non_single_typed_single": 0,
            "injected": {"cases": 10, "refused": 10},
        },
        "T5": {"met": True, "recall": 1.0, "precision": 1.0},
        "T6": {"met": True, "cases": 40, "refused": 40},
        "T7": {"met": True, "monolingual": 1.0},
        "T8": {"met": True, "rate": 1.0},
    }
    return {**base, **{name: {**base[name], **value} for name, value in overrides.items()}}


def test_the_verdict_rule_of_decision_579(two: harness.Lmf1Profile) -> None:
    gated = two.gated
    verdict = functools.partial(harness.run_verdict, rows_complete=True)
    assert verdict(two, _results(), gated)["verdict"] == "pass"
    # 2 points under the registered 0.95: a narrow miss.
    near = _results(T3={"met": False, "uncovered_agreement": 0.93})
    assert verdict(two, near, gated)["verdict"] == "narrow_miss"
    assert verdict(two, near, gated)["gaps_points"]["T3"] == pytest.approx(2.0)
    # 7 points under: a miss.
    far = _results(T3={"met": False, "uncovered_agreement": 0.88})
    assert verdict(two, far, gated)["verdict"] == "miss"
    # Exactly 5 points is still narrow, a hair more is not.
    edge = _results(T8={"met": False, "rate": 0.90})
    assert verdict(two, edge, gated)["verdict"] == "narrow_miss"
    over = _results(T8={"met": False, "rate": 0.899})
    assert verdict(two, over, gated)["verdict"] == "miss"
    # One false authority anywhere is a miss, however close the rates are.
    for name, key in (
        ("T1", "false_authority"),
        ("T3", "uncovered_false_authority"),
        ("T4", "non_single_typed_single"),
        ("T2", "list_safe_model_unsafe_rows"),
    ):
        wrong = _results(**{name: {"met": False, key: 1}}, T8={"met": False, "rate": 0.94})
        assert verdict(two, wrong, gated)["verdict"] == "miss", name
    # A missed threshold without a rate (fewer corrupted cases than registered) is a miss.
    short = _results(T6={"met": False, "cases": 39, "refused": 39})
    assert verdict(two, short, gated)["verdict"] == "miss"
    # No data on a gated threshold: never a pass, never a narrow miss.
    unknown = _results(T5={"met": None})
    assert verdict(two, unknown, gated)["verdict"] == "incomplete"


def test_the_narrow_miss_width_is_a_profile_value(two: harness.Lmf1Profile) -> None:
    rule = two.verdict
    assert rule is not None
    near = _results(T3={"met": False, "uncovered_agreement": 0.93})
    assert harness.run_verdict(two, near, two.gated, rows_complete=True)["verdict"] == "narrow_miss"
    tight = two.model_copy(update={"verdict": rule.model_copy(update={"narrow_miss_points": 1.0})})
    assert harness.run_verdict(tight, near, two.gated, rows_complete=True)["verdict"] == "miss"
    # The allowed false authority is a profile value too (default 0, decision 579).
    lenient = two.model_copy(
        update={"verdict": rule.model_copy(update={"narrow_miss_max_false_authority": 1})}
    )
    one_wrong = _results(T1={"met": False, "false_authority": 1})
    assert harness.run_verdict(two, one_wrong, two.gated, rows_complete=True)["verdict"] == "miss"
    assert (
        harness.run_verdict(lenient, one_wrong, two.gated, rows_complete=True)["verdict"]
        == "narrow_miss"
    )
    two_wrong = _results(T1={"met": False, "false_authority": 2})
    assert (
        harness.run_verdict(lenient, two_wrong, two.gated, rows_complete=True)["verdict"] == "miss"
    )


@settings(max_examples=60, deadline=None)
@given(measured=st.floats(min_value=0.0, max_value=1.0, allow_nan=False))
def test_a_t8_miss_is_narrow_exactly_when_it_is_within_the_registered_width(
    two: harness.Lmf1Profile, measured: float
) -> None:
    registered = two.thresholds.t8_identical
    met = measured >= registered
    result = _results(T8={"met": met, "rate": measured})
    out = harness.run_verdict(two, result, two.gated, rows_complete=True)
    gap = max(0.0, (registered - measured) * 100.0)
    expected = "pass" if met else ("narrow_miss" if gap <= 5.0 else "miss")
    assert out["verdict"] == expected


@pytest.mark.parametrize(
    "seconds,median,p95",
    [
        ([4.0], 4.0, 4.0),
        ([1.0, 3.0], 2.0, 3.0),
        ([float(n) for n in range(1, 21)], 10.5, 19.0),
        ([float(n) for n in range(1, 41)], 20.5, 38.0),
        ([float(n) for n in range(100, 0, -1)], 50.5, 95.0),
    ],
)
def test_latency_is_a_median_and_a_nearest_rank_p95(
    seconds: list[float], median: float, p95: float
) -> None:
    units = {f"u{n}": {"seconds": value} for n, value in enumerate(seconds)}
    assert harness.latency_seconds(units) == {
        "units": len(seconds),
        "median_seconds": median,
        "p95_seconds": p95,
    }
    assert harness.latency_seconds({})["median_seconds"] is None

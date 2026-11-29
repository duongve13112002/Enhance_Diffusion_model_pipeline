"""Decision 305 (R-253, R-218, R-249): named methods and the per-method comparison report.

The run folders here are hand-written labelled fixtures in the R3-E2E driver's document
shapes (``environment.json``, ``plan.json``, ``run-summary.json``); no model, service or
provider runs. The profiles are the tracked ones, validated by the real loader.
"""

from __future__ import annotations

import ast
import hashlib
import itertools
import json
import math
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.correction_jobs import CorrectionJobState
from image_correction.generation_jobs import TERMINAL_STATES
from image_correction.method_comparison import (
    E2E_EDIT_PLAN_SCHEMA,
    E2E_PLAN_SCHEMA,
    GATE_RELAXING_CANDIDATES,
    LABELS_SCHEMA,
    METHOD_LABEL_KEYS,
    METHOD_SETTINGS,
    REPORT_SCHEMA,
    SPEC_SCHEMA,
    STATUS_CLASSES,
    ComparisonError,
    ComparisonSpec,
    JobRow,
    LoadedRun,
    TargetCheck,
    build_report,
    comparison_report,
    method_labels,
    nearest_rank,
    read_spec,
    render_markdown,
    target_verdict,
)
from image_correction.paths import ProjectPaths
from scripts.r3_e2e import method_comparison_report as cli
from scripts.r3_e2e import run_generation_e2e as driver
from tests.unit.count_qualification_doubles import bound_block, with_block

ROOT = Path(__file__).resolve().parents[2]
DRIVER = ROOT / "scripts" / "r3_e2e" / "run_generation_e2e.py"
RUNTIME_A = "a" * 64
RUNTIME_B = "b" * 64
PLAN_SHA = "c" * 64
H200 = ["NVIDIA H200, 143771 MiB, 570.86"]
OUTPUT_ROOT = "runs/e2e"
CASES: list[dict[str, Any]] = [
    {
        "case_id": f"case-{index}",
        "prompt": f"labelled fixture prompt {index}",
        "n": 1,
        "generator_id": None,
        "seed": index,
        "allow_cloud": False,
        "aspect_ratio": None,
        "size": None,
    }
    for index in range(3)
]
PROFILES = (
    "configs/dev.yaml",
    "configs/linux-h200.yaml",
    "configs/evaluation/r3-gen-8gb-correction.example.yaml",
)


def methods(**changes: str) -> dict[str, str]:
    labels = dict.fromkeys(METHOD_LABEL_KEYS, "fixture")
    labels["relative_count"] = "cross_check:sam"
    return labels | changes


def row(case_id: str, status: str, wall: Any = 10.0, passed: Any = None) -> dict[str, Any]:
    document: dict[str, Any] = {"case_id": case_id, "status": status, "pipeline_passed": passed}
    if status == "completed" and passed is None:
        document["pipeline_passed"] = True
    if wall is not None:
        document["driver_wall_seconds"] = wall
    return document


def write_json(path: Path, document: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")


def write_run(
    root: Path,
    name: str,
    rows: list[dict[str, Any]] | None = None,
    *,
    runtime: str = RUNTIME_A,
    labels: dict[str, str] | None = None,
    gpu: list[str] | None = H200,
    cases: list[dict[str, Any]] | None = None,
    service: dict[str, Any] | None = None,
    deadline: float = 900.0,
    environment: dict[str, Any] | None = None,
    summary: dict[str, Any] | None = None,
    plan: dict[str, Any] | None = None,
) -> str:
    """Write a labelled run folder under ``runs/e2e`` and return its relative path."""

    cases = CASES if cases is None else cases
    rows = [row(item["case_id"], "completed") for item in cases] if rows is None else rows
    directory = root / OUTPUT_ROOT / name
    write_json(
        directory / "environment.json",
        {
            "runtime_config_sha256": runtime,
            "gpu": gpu,
            "generation_service": service or {"mode": "in_process"},
            "methods": methods() if labels is None else labels,
        }
        | (environment or {}),
    )
    write_json(
        directory / "plan.json",
        {
            "plan_sha256": PLAN_SHA,
            "plan": {
                "schema": E2E_PLAN_SCHEMA,
                "output_root": OUTPUT_ROOT,
                "job_deadline_seconds": deadline,
                "cases": cases,
            }
            | (plan or {}),
        },
    )
    write_json(
        directory / "run-summary.json",
        {"run_id": name, "abort_code": None, "cases": rows} | (summary or {}),
    )
    return f"{OUTPUT_ROOT}/{name}"


def write_labels(root: Path, name: str, labels: dict[str, str], /, **fields: Any) -> str:
    path = f"runs/labels/{name}.json"
    document = {"schema": LABELS_SCHEMA, "run_id": name, "plan_sha256": PLAN_SHA, "labels": labels}
    write_json(root / path, document | fields)
    return path


def write_spec(root: Path, runs: list[dict[str, Any]], /, **fields: Any) -> str:
    document = {
        "schema": SPEC_SCHEMA,
        "latency_target_seconds": 40.0,
        "target_percentile": 95,
        "small_n_threshold": 2,
        "runs": [{"state": "warm", "labels": None} | item for item in runs],
    } | fields
    write_json(root / "configs" / "spec.json", document)
    return "configs/spec.json"


def report_for(root: Path, *runs: dict[str, Any], **fields: Any) -> dict[str, Any]:
    return build_report(ProjectPaths(root), write_spec(root, list(runs), **fields))


def refusal(root: Path, *runs: dict[str, Any], **fields: Any) -> str:
    with pytest.raises(ComparisonError) as caught:
        report_for(root, *runs, **fields)
    return caught.value.code


# --- named methods (305.4) -----------------------------------------------------------------


@pytest.mark.parametrize("path", PROFILES)
def test_every_tracked_profile_names_each_method_and_keeps_the_certain_default(path: str) -> None:
    labels = method_labels(load_runtime_settings(path, ROOT).settings)
    assert tuple(labels) == METHOD_LABEL_KEYS
    assert all(isinstance(value, str) and value for value in labels.values())
    # Production profiles keep method B with the SAM counter and an unqualified vlm route.
    assert labels["relative_count"] == "cross_check:sam"
    assert labels["count_route"] == "vlm:qualify_only"
    assert labels["count_enforcement"] == (
        "generation:qualified_route,editor_placed_add:qualified_route"
    )


def _variant(path: str, **changes: Any) -> RuntimeSettings:
    """A tracked profile with count_verification values changed and revalidated."""

    return with_block(load_runtime_settings(path, ROOT).settings, **changes)


def test_a_variant_profile_is_labelled_by_its_own_validated_values() -> None:
    path = "configs/evaluation/r3-gen-8gb-correction.example.yaml"
    base = method_labels(load_runtime_settings(path, ROOT).settings)
    variant = method_labels(
        _variant(
            path,
            relative_count={"method": "unverified"},
            sam=None,
            use="attest",
            qualification=bound_block(),
            enforcement={"generation": "verifier_status", "editor_placed_add": "qualified_route"},
        )
    )
    assert variant["relative_count"] == "unverified"
    assert variant["count_route"] == "vlm:attest"
    assert variant["count_enforcement"] == (
        "generation:verifier_status,editor_placed_add:qualified_route"
    )
    changed = {key for key in METHOD_LABEL_KEYS if base[key] != variant[key]}
    assert changed == {"relative_count", "count_route", "count_enforcement"}


def test_a_profile_without_a_block_is_labelled_absent_never_guessed() -> None:
    settings = load_runtime_settings("configs/dev.yaml", ROOT).settings
    labels = method_labels(
        settings.model_copy(update={"correction": None, "claude": None, "count_verification": None})
    )
    for key in ("relative_count", "count_route", "count_enforcement", "edit_batching"):
        assert labels[key] == "absent"
    assert labels["claude_escalation"] == "absent"


@pytest.mark.parametrize("value", [None, {}, "configs/dev.yaml", object()])
def test_method_labels_need_validated_settings(value: Any) -> None:
    with pytest.raises(TypeError, match="validated RuntimeSettings"):
        method_labels(value)


def test_the_inventory_names_existing_keys_and_lists_gate_relaxations_for_the_user() -> None:
    # Pre-mortem 6.1: a gate-relaxing variant is a candidate for the user, never a method.
    assert len(set(METHOD_LABEL_KEYS)) == len(METHOD_SETTINGS)
    for item in METHOD_SETTINGS:
        assert item.label and item.source and item.tradeoff
    # A variant that would relax a gate is listed for a user decision, never selectable.
    assert GATE_RELAXING_CANDIDATES and all("R-0" in item for item in GATE_RELAXING_CANDIDATES)
    assert not any("whole_only" in key for key in METHOD_LABEL_KEYS)


def test_the_driver_writes_the_labels_from_the_resolved_settings() -> None:
    # Pre-mortem 1.2: the run's method comes from its own validated settings, never a flag.
    tree = ast.parse(DRIVER.read_text(encoding="utf-8"))
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "method_labels"
    ]
    assert [ast.unparse(node.args[0]) for node in calls] == ["resolved.settings"]


# --- status allowlist ------------------------------------------------------------------------


def _driver_strings() -> set[str]:
    tree = ast.parse(DRIVER.read_text(encoding="utf-8"))
    return {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }


def test_the_status_allowlist_is_exactly_the_driver_vocabulary() -> None:
    deadline = {
        f"{how}_{kind}"
        for how in ("deadline_cancelled", "deadline_not_terminal")
        for kind in ("job", "run")
    }
    strings = _driver_strings()
    skips = {value for value in strings if value.startswith("skipped_")}
    refusals = {"evidence_incomplete", "service_error", "submit_refused"}
    assert refusals <= strings and {"deadline_cancelled", "deadline_not_terminal"} <= strings
    # An edit case ends on a correction terminal state or a review pause (``EditJob.terminal``).
    edit_settled = {
        state.value for state in CorrectionJobState if state.is_terminal or state.is_review_pause
    }
    expected = (
        {state.value for state in TERMINAL_STATES} | edit_settled | deadline | skips | refusals
    )
    assert set(STATUS_CLASSES) == expected
    assert {
        STATUS_CLASSES[state.value] for state in CorrectionJobState if state.is_review_pause
    } == {"unverified"}
    assert (driver.PLAN_SCHEMA, driver.EDIT_PLAN_SCHEMA) == (E2E_PLAN_SCHEMA, E2E_EDIT_PLAN_SCHEMA)
    # Only the pipeline's own pass state is a pass.
    assert [key for key, value in STATUS_CLASSES.items() if value == "passed"] == ["completed"]


def test_an_unknown_status_refuses_the_report(project_tmp: Path) -> None:
    rows = [row("case-0", "completed"), row("case-1", "succeeded"), row("case-2", "failed")]
    assert refusal(project_tmp, {"run_directory": write_run(project_tmp, "r1", rows)}) == (
        "row_status_unknown"
    )


@pytest.mark.parametrize("passed", [None, False, "true", 1])
def test_a_completed_row_without_the_pipeline_pass_is_corrupt(
    project_tmp: Path, passed: Any
) -> None:
    rows = [row("case-0", "completed"), row("case-1", "failed"), row("case-2", "failed")]
    rows[0]["pipeline_passed"] = passed
    assert refusal(project_tmp, {"run_directory": write_run(project_tmp, "r1", rows)}) == (
        "row_inconsistent"
    )


@pytest.mark.parametrize("wall", ["missing", -0.5, True, "12.0", None])
def test_a_job_that_ran_needs_a_finite_wall_time(project_tmp: Path, wall: Any) -> None:
    rows = [row("case-0", "completed"), row("case-1", "failed"), row("case-2", "timed_out")]
    if wall == "missing":
        del rows[2]["driver_wall_seconds"]
    else:
        rows[2]["driver_wall_seconds"] = wall
    assert refusal(project_tmp, {"run_directory": write_run(project_tmp, "r1", rows)}) == (
        "row_wall_time_invalid"
    )


# --- latency ----------------------------------------------------------------------------


def test_nearest_rank_is_the_documented_definition() -> None:
    values = [float(index) for index in range(1, 21)]
    assert nearest_rank(values, 95) == 19.0 and nearest_rank(values, 50) == 10.0
    assert nearest_rank([3.0], 95) == 3.0
    assert nearest_rank(values[:10], 95) == 10.0  # n <= 20: p95 is the maximum
    with pytest.raises(ValueError):
        nearest_rank([], 95)
    for percentile in (0, 101, 95.0, True):
        with pytest.raises(ValueError):
            nearest_rank(values, percentile)  # type: ignore[arg-type]


def job(job_class: str, wall: float | None, label: Any = None) -> JobRow:
    status = {
        "passed": "completed",
        "unverified": "completed_unverified",
        "failed": "failed",
        "timed_out": "timed_out",
        "unmeasured": "skipped_run_deadline",
    }[job_class]
    return JobRow("case", status, job_class, wall, label)  # type: ignore[arg-type]


def verdicts(jobs: list[JobRow], target: float = 40.0) -> tuple[str, str | None, str | None]:
    check = target_verdict(jobs, target_seconds=target, percentile=95)
    return (
        check.verdict,
        None if check.normal_path is None else check.normal_path.verdict,
        None if check.all_jobs is None else check.all_jobs.verdict,
    )


def test_fast_failures_never_lower_the_normal_path_percentile() -> None:
    # Review finding 1 (R-249 binds the jobs whose first edit or generation passes).
    jobs = [job("failed", 3.0)] * 2 + [job("passed", 30.0)] * 17 + [job("passed", 45.0)]
    check = target_verdict(jobs, target_seconds=40.0, percentile=95)
    assert verdicts(jobs) == ("not_met", "not_met", "met")
    assert check.normal_path is not None and check.all_jobs is not None
    assert check.normal_path.percentile_seconds == 45.0 and check.normal_path.jobs == 18
    assert check.all_jobs.percentile_seconds == 30.0 and check.all_jobs.jobs == 20
    # The sibling form: fast unverified jobs dilute the same way.
    unverified = [job("unverified", 3.0)] * 2 + jobs[2:]
    assert verdicts(unverified) == ("not_met", "not_met", "met")
    # Slow failures keep the all-jobs population from meeting it, whatever the passes do.
    slow = [job("passed", 10.0)] * 18 + [job("failed", 90.0)] * 2
    assert verdicts(slow) == ("not_met", "met", "not_met")
    # No pass: nothing is known to be on the normal path, so the target is never met.
    assert verdicts([job("failed", 1.0)] * 20) == ("undetermined", "undetermined", "met")


def test_a_timed_out_job_is_a_lower_bound_never_a_survivor() -> None:
    # Pre-mortem 3.2: nine jobs of 20 s and one timed out at 600 s.
    jobs = [job("passed", 20.0)] * 9 + [job("timed_out", 600.0)]
    check = target_verdict(jobs, target_seconds=40.0, percentile=95)
    # It might be a cut normal-path job (then far above 40 s) or a cut failure.
    assert verdicts(jobs) == ("not_met", "undetermined", "not_met")
    assert check.all_jobs is not None and check.all_jobs.percentile_seconds == 600.0
    assert check.all_jobs.percentile_worst_case_seconds is None
    assert check.normal_path is not None and check.normal_path.timed_out_jobs == 1
    assert check.normal_path.percentile_seconds == 20.0
    # Timed out at 30 s: the observed p95 meets 40 s, but the job might have taken longer.
    jobs[-1] = job("timed_out", 30.0)
    assert verdicts(jobs) == ("undetermined", "undetermined", "undetermined")
    # Twenty jobs: the 19th value is p95, so the one censored job is above it either way.
    many = [job("passed", 20.0)] * 19 + [job("timed_out", 30.0)]
    check = target_verdict(many, target_seconds=40.0, percentile=95)
    assert verdicts(many) == ("met", "met", "met")
    assert check.normal_path is not None and check.normal_path.percentile_worst_case_seconds == 20.0


def test_a_job_that_never_ran_leaves_the_target_without_a_verdict() -> None:
    jobs = [job("passed", 1.0)] * 5 + [job("unmeasured", None)]
    assert target_verdict(jobs, target_seconds=40.0, percentile=95) == TargetCheck(
        "not_comparable", None, None
    )
    assert verdicts([]) == ("not_comparable", None, None)
    with pytest.raises(ValueError):
        target_verdict([job("failed", None)], target_seconds=40.0, percentile=95)


FINISHED = st.tuples(
    st.sampled_from(("passed", "unverified", "failed")),
    st.floats(min_value=0.0, max_value=5_000.0, allow_nan=False),
)
WALL = st.floats(min_value=0.0, max_value=5_000.0, allow_nan=False)


def _oracle(values: list[list[float]], target: float, percentile: int) -> str:
    """The verdict over every possible population: met or not met in all of them."""

    meets = {nearest_rank(population, percentile) <= target for population in values}
    return "met" if meets == {True} else "not_met" if meets == {False} else "undetermined"


@given(
    finished=st.lists(FINISHED, max_size=30),
    timed_out=st.lists(WALL, max_size=4),
    target=st.floats(min_value=0.5, max_value=5_000.0),
    percentile=st.sampled_from((50, 95)),
)
def test_property_each_population_holds_for_every_censored_outcome(
    finished: list[tuple[str, float]], timed_out: list[float], target: float, percentile: int
) -> None:
    rows = tuple(job(name, wall) for name, wall in finished) + tuple(
        job("timed_out", wall) for wall in timed_out
    )
    if not rows:
        return
    spec = ComparisonSpec.model_validate(
        {
            "schema": SPEC_SCHEMA,
            "latency_target_seconds": target,
            "target_percentile": percentile,
            "small_n_threshold": 20,
            "runs": [{"run_directory": "runs/x", "state": "warm", "labels": None}],
        }
    )
    (group,) = comparison_report(spec, [loaded(rows)], spec_sha256=PLAN_SHA)["groups"]
    passed = [wall for name, wall in finished if name == "passed"]
    walls = [wall for _, wall in finished] + timed_out
    latency = group["latency"]
    assert latency["all_jobs"]["p95_seconds"] == nearest_rank(walls, 95)
    assert latency["all_jobs"]["p50_seconds"] == nearest_rank(walls, 50)
    assert latency["all_jobs"]["measured"] == len(rows)
    assert latency["all_jobs"]["lower_bound"] is bool(timed_out)
    assert latency["passed"]["measured"] == len(passed)
    assert latency["passed"]["p95_seconds"] == (nearest_rank(passed, 95) if passed else None)
    assert latency["passed"]["lower_bound"] is False
    assert sum(group["rates"].values()) == pytest.approx(1.0)
    # A timed-out job lasted at least its wall time: at it, or above any target (``inf``).
    # On the normal path each one may also be outside the population (a cut failure).
    every_job = [
        [wall for _, wall in finished] + list(choice)
        for choice in itertools.product(*[(wall, math.inf) for wall in timed_out])
    ]
    normal = [
        passed + [value for value in choice if value is not None]
        for choice in itertools.product(*[(None, wall, math.inf) for wall in timed_out])
    ]
    expected_normal = _oracle(normal, target, percentile) if passed else "undetermined"
    expected_all = _oracle(every_job, target, percentile)
    target_document = group["target"]
    assert target_document["normal_path"]["verdict"] == expected_normal
    assert target_document["all_jobs"]["verdict"] == expected_all
    pair = {expected_normal, expected_all}
    expected = "met" if pair == {"met"} else "not_met" if "not_met" in pair else "undetermined"
    assert target_document["verdict"] == expected


def loaded(
    jobs: tuple[JobRow, ...],
    *,
    run_id: str = "run",
    labels: tuple[tuple[str, str], ...] | None = None,
    runtime: str = RUNTIME_A,
    gpu: tuple[str, ...] | None = tuple(H200),
    state: str = "warm",
    labelled: bool = False,
    deadline: float = 900.0,
) -> LoadedRun:
    """A test-only validated run (the comparison logic without the folder reader)."""

    from image_correction.method_comparison import CaseIdentity

    return LoadedRun(
        run_id=run_id,
        run_directory=f"runs/{run_id}",
        plan_sha256=PLAN_SHA,
        runtime_config_sha256=runtime,
        gpu=gpu,
        methods=labels or tuple(methods().items()),
        state=state,  # type: ignore[arg-type]
        job_deadline_seconds=deadline,
        cases=(CaseIdentity("case", "d" * 64, 1, None, 0, False),),
        jobs=jobs,
        labelled=labelled,
    )


# --- the report -------------------------------------------------------------------------


def test_a_report_groups_each_method_and_counts_every_job(project_tmp: Path) -> None:
    b_rows = [
        row("case-0", "completed", 30.0),
        row("case-1", "completed_unverified", 35.0),
        row("case-2", "timed_out", 900.0),
    ]
    a_rows = [
        row("case-0", "completed_unverified", 20.0),
        row("case-1", "failed", 5.0),
        row("case-2", "skipped_run_deadline", None),
    ]
    method_a = methods(relative_count="unverified")
    report = report_for(
        project_tmp,
        {"run_directory": write_run(project_tmp, "method-b", b_rows)},
        {
            "run_directory": write_run(
                project_tmp, "method-a", a_rows, labels=method_a, runtime=RUNTIME_B
            )
        },
    )
    assert report["schema"] == REPORT_SCHEMA
    assert report["varying_labels"] == ["relative_count"]
    assert report["quality"] == {"judged": False, "judge": "user"}
    first, second = report["groups"]
    assert first["methods"]["relative_count"] == "cross_check:sam"
    assert first["counts"] == {
        "passed": 1,
        "unverified": 1,
        "failed": 0,
        "timed_out": 1,
        "unmeasured": 0,
    }
    assert first["rates"]["passed"] == pytest.approx(1 / 3)
    every, passed = first["latency"]["all_jobs"], first["latency"]["passed"]
    assert every["p95_seconds"] == 900.0 and every["p50_seconds"] == 35.0 and every["lower_bound"]
    assert passed == {
        "measured": 1,
        "p50_seconds": 30.0,
        "p95_seconds": 30.0,
        "small_n": True,
        "lower_bound": False,
    }
    assert first["target"]["verdict"] == "not_met"
    assert first["target"]["normal_path"] == {
        "verdict": "undetermined",
        "jobs": 1,
        "timed_out_jobs": 1,
        "percentile_seconds": 30.0,
        "percentile_worst_case_seconds": None,
    }
    assert first["target"]["all_jobs"]["verdict"] == "not_met"
    assert second["counts"]["unmeasured"] == 1 and second["target"]["verdict"] == "not_comparable"
    assert second["target"]["normal_path"] is None and second["target"]["all_jobs"] is None
    assert second["latency"]["all_jobs"]["measured"] == 2
    assert second["latency"]["passed"]["measured"] == 0
    assert second["latency"]["passed"]["p95_seconds"] is None
    codes = [item["code"] for item in report["warnings"]]
    assert codes.count("censored_latency") == 1
    json.dumps(report, allow_nan=False)
    text = render_markdown(report)
    assert "relative_count=unverified" in text and "not measured" in text


def test_the_latency_target_comes_from_the_spec(project_tmp: Path) -> None:
    # Pre-mortem 4.1: no hidden source default; the spec names the target.
    run = {"run_directory": write_run(project_tmp, "r1")}
    fast = report_for(project_tmp, run, latency_target_seconds=12.0)
    slow = report_for(project_tmp, run, latency_target_seconds=8.0)
    assert fast["groups"][0]["target"]["verdict"] == "met"
    assert slow["groups"][0]["target"]["verdict"] == "not_met"
    assert slow["latency_target_seconds"] == 8.0


def test_a_small_sample_is_flagged_against_the_configured_threshold(project_tmp: Path) -> None:
    # Pre-mortem 3.1.
    run = {"run_directory": write_run(project_tmp, "r1")}
    flagged = report_for(project_tmp, run, small_n_threshold=50)
    for population in ("passed", "all_jobs"):
        assert flagged["groups"][0]["latency"][population]["small_n"] is True
        warning = {"code": "small_n", "group": 1, "population": population, "measured": 3}
        assert warning in flagged["warnings"]
    plain = report_for(project_tmp, run, small_n_threshold=3)
    assert plain["groups"][0]["latency"]["passed"]["small_n"] is False
    assert all(item["code"] != "small_n" for item in plain["warnings"])
    # Fewer passes than jobs: only the normal-path population is small.
    mixed = {
        "run_directory": write_run(
            project_tmp,
            "r2",
            [row("case-0", "completed"), row("case-1", "failed"), row("case-2", "failed")],
        )
    }
    small = report_for(project_tmp, mixed, small_n_threshold=3)["warnings"]
    assert [item.get("population") for item in small if item["code"] == "small_n"] == ["passed"]


@pytest.mark.parametrize(
    "change",
    [
        {"prompt": "another prompt"},
        {"seed": 99},
        {"n": 2},
        {"generator_id": "other"},
        {"allow_cloud": True},
        {"case_id": "case-9"},
        {"aspect_ratio": "16:9"},
        {"size": "768x1024"},
    ],
)
def test_runs_of_unequal_prompt_sets_are_refused(project_tmp: Path, change: dict[str, Any]) -> None:
    # Pre-mortem 3.4: methods are compared only on the same prompt set.
    cases = [dict(item) for item in CASES]
    cases[1] |= change
    first = write_run(project_tmp, "r1")
    second = write_run(project_tmp, "r2", cases=cases)
    assert refusal(project_tmp, {"run_directory": first}, {"run_directory": second}) == (
        "unequal_prompt_sets"
    )


def test_a_reordered_or_shorter_prompt_set_is_unequal(project_tmp: Path) -> None:
    first = write_run(project_tmp, "r1")
    second = write_run(project_tmp, "r2", cases=list(reversed(CASES)))
    third = write_run(project_tmp, "r3", cases=CASES[:2])
    for other in (second, third):
        assert refusal(project_tmp, {"run_directory": first}, {"run_directory": other}) == (
            "unequal_prompt_sets"
        )


# --- a reused baseline: the first cases of a larger run (decision 495) ------------------------


def _reuse_pair(root: Path, ids: list[str]) -> tuple[dict[str, Any], dict[str, Any]]:
    """A 3-case main run read for ``ids`` and a variant run of exactly those cases."""

    rows = [
        row("case-0", "completed", 40.0),
        row("case-1", "completed", 12.0),
        row("case-2", "failed"),
    ]
    main = write_run(root, "main", rows)
    chosen = [item for item in CASES if item["case_id"] in ids]
    variant = write_run(
        root,
        "variant",
        [row(item["case_id"], "completed", 8.0) for item in chosen],
        cases=chosen,
        runtime=RUNTIME_B,
        labels=methods(relative_count="unverified"),
    )
    return (
        {"run_directory": main, "case_ids": ids},
        {"run_directory": variant},
    )


def test_a_larger_run_stands_in_for_a_method_on_the_named_cases_only(project_tmp: Path) -> None:
    reused, variant = _reuse_pair(project_tmp, ["case-0", "case-1"])
    report = report_for(project_tmp, reused, variant)
    assert report["prompt_set"]["cases"] == 2
    by_method = {group["methods"]["relative_count"]: group for group in report["groups"]}
    base = by_method["cross_check:sam"]
    # The failed third case of the main run is outside the selection and never counted.
    assert base["jobs"] == 2 and base["counts"]["failed"] == 0 and base["counts"]["passed"] == 2
    assert base["latency"]["all_jobs"]["p95_seconds"] == 40.0
    assert base["latency"]["all_jobs"]["measured"] == 2
    (run,) = base["runs"]
    summary = (project_tmp / "runs/e2e/main/run-summary.json").read_bytes()
    assert run["selected_case_ids"] == ["case-0", "case-1"]
    assert run["summary_sha256"] == hashlib.sha256(summary).hexdigest()
    (other,) = by_method["unverified"]["runs"]
    assert other["selected_case_ids"] is None and len(other["summary_sha256"]) == 64


def test_the_whole_main_run_is_not_the_prompt_set_of_the_shorter_variant(
    project_tmp: Path,
) -> None:
    reused, variant = _reuse_pair(project_tmp, ["case-0", "case-1"])
    reused.pop("case_ids")
    assert refusal(project_tmp, reused, variant) == "unequal_prompt_sets"


@pytest.mark.parametrize(
    ("ids", "code"),
    [
        (["case-0", "case-9"], "case_ids_unknown"),
        (["case-0", "case-0"], "case_ids_unknown"),
        (["case-1", "case-0"], "case_ids_out_of_order"),
    ],
)
def test_a_case_selection_must_be_known_unique_and_in_plan_order(
    project_tmp: Path, ids: list[str], code: str
) -> None:
    reused, variant = _reuse_pair(project_tmp, ["case-0", "case-1"])
    reused["case_ids"] = ids
    assert refusal(project_tmp, reused, variant) == code


def test_a_selection_of_other_cases_is_a_different_prompt_set(project_tmp: Path) -> None:
    reused, variant = _reuse_pair(project_tmp, ["case-0", "case-1"])
    reused["case_ids"] = ["case-1", "case-2"]
    assert refusal(project_tmp, reused, variant) == "unequal_prompt_sets"


@pytest.mark.parametrize("ids", [[], "case-0", [""], [1]])
def test_an_invalid_case_selection_is_a_refused_spec(project_tmp: Path, ids: Any) -> None:
    reused, variant = _reuse_pair(project_tmp, ["case-0", "case-1"])
    reused["case_ids"] = ids
    assert refusal(project_tmp, reused, variant) == "spec_invalid"


# --- edit flow (F4) ---------------------------------------------------------------------------

EDIT_CASES = [
    {
        "case_id": f"edit-{index}",
        "prompt": f"labelled fixture edit {index}",
        "source_image": f"data/e2e/source-{index}.png",
        "source_sha256": str(index) * 64,
    }
    for index in range(3)
]
EDIT_PLAN = {
    "schema": E2E_EDIT_PLAN_SCHEMA,
    "provider_profile_id": "local-sdxl-inpaint",
    "policy": {"allow_cloud": False, "max_extra_vlm_calls": 1},
}


def write_edit_run(
    root: Path, name: str, rows: list[dict[str, Any]] | None = None, **kw: Any
) -> str:
    plan = EDIT_PLAN | kw.pop("plan", {})
    return write_run(root, name, rows, cases=kw.pop("cases", EDIT_CASES), plan=plan, **kw)


def test_two_methods_on_one_edit_prompt_set_are_compared(project_tmp: Path) -> None:
    rows = [
        row("edit-0", "completed_unverified"),
        row("edit-1", "awaiting_candidate_review"),
        row("edit-2", "needs_review"),
    ]
    first = write_edit_run(
        project_tmp,
        "a",
        rows,
        runtime=RUNTIME_B,
        labels=methods(relative_count="unverified"),
    )
    second = write_edit_run(project_tmp, "b")
    report = report_for(project_tmp, {"run_directory": first}, {"run_directory": second})
    assert report["prompt_set"]["flow"] == "edit" and report["prompt_set"]["cases"] == 3
    assert "relative_count" in report["varying_labels"]
    by_method = {group["methods"]["relative_count"]: group for group in report["groups"]}
    # A review pause is a settled job that did not pass automatically.
    assert by_method["unverified"]["counts"]["unverified"] == 3
    assert by_method["cross_check:sam"]["counts"]["passed"] == 3
    assert "Prompt set: 3 edit cases" in render_markdown(report)


def test_an_edit_prompt_set_never_equals_a_generation_prompt_set(project_tmp: Path) -> None:
    cases = [item | {"case_id": f"edit-{index}"} for index, item in enumerate(CASES)]
    generation = write_run(project_tmp, "g", cases=cases)
    edit = write_edit_run(project_tmp, "e")
    assert refusal(project_tmp, {"run_directory": generation}, {"run_directory": edit}) == (
        "unequal_prompt_sets"
    )


@pytest.mark.parametrize(
    ("case_change", "plan_change"),
    [
        ({"prompt": "another edit"}, {}),
        ({"source_sha256": "f" * 64}, {}),
        ({"case_id": "edit-9"}, {}),
        ({}, {"provider_profile_id": "local-flux2"}),
        ({}, {"policy": {"allow_cloud": False, "max_extra_vlm_calls": 0}}),
    ],
)
def test_edit_runs_differing_in_a_bound_field_are_unequal(
    project_tmp: Path, case_change: dict[str, Any], plan_change: dict[str, Any]
) -> None:
    cases = [dict(item) for item in EDIT_CASES]
    cases[1] |= case_change
    first = write_edit_run(project_tmp, "r1")
    second = write_edit_run(project_tmp, "r2", cases=cases, plan=plan_change)
    assert refusal(project_tmp, {"run_directory": first}, {"run_directory": second}) == (
        "unequal_prompt_sets"
    )


def test_a_moved_source_with_the_same_bytes_is_the_same_prompt_set(project_tmp: Path) -> None:
    # The source digest binds the case; its project path is where this machine keeps it.
    cases = [item | {"source_image": f"runs/sources/{item['case_id']}.png"} for item in EDIT_CASES]
    first = write_edit_run(project_tmp, "r1")
    second = write_edit_run(project_tmp, "r2", cases=cases)
    report = report_for(project_tmp, {"run_directory": first}, {"run_directory": second})
    assert len(report["groups"]) == 1 and report["groups"][0]["jobs"] == 6


def test_the_generation_prompt_set_digest_is_unchanged_by_the_edit_flow(project_tmp: Path) -> None:
    report = report_for(project_tmp, {"run_directory": write_run(project_tmp, "r1")})
    legacy = json.dumps(
        [
            [
                item["case_id"],
                hashlib.sha256(item["prompt"].encode("utf-8")).hexdigest(),
                item["n"],
                item["generator_id"],
                item["seed"],
                item["allow_cloud"],
            ]
            for item in CASES
        ],
        separators=(",", ":"),
    )
    assert report["prompt_set"]["flow"] == "generation"
    assert report["prompt_set"]["sha256"] == hashlib.sha256(legacy.encode("utf-8")).hexdigest()


@pytest.mark.parametrize(
    ("case_change", "plan_change"),
    [
        ({"n": 1}, {}),
        ({"source_sha256": "z" * 64}, {}),
        ({"source_image": None}, {}),
        ({"prompt": 3}, {}),
        ({}, {"provider_profile_id": None}),
        ({}, {"policy": ["allow_cloud"]}),
    ],
)
def test_a_malformed_edit_plan_is_refused(
    project_tmp: Path, case_change: dict[str, Any], plan_change: dict[str, Any]
) -> None:
    cases = [dict(item) for item in EDIT_CASES]
    cases[0] |= case_change
    run = write_edit_run(project_tmp, "r1", cases=cases, plan=plan_change)
    assert refusal(project_tmp, {"run_directory": run}) == "plan_invalid"


V1_CASES = [
    {key: value for key, value in item.items() if key not in {"aspect_ratio", "size"}}
    for item in CASES
]


def test_a_v1_run_is_the_same_prompt_set_as_a_v2_run_with_default_geometry(
    project_tmp: Path,
) -> None:
    # Earlier evidence (/1, no geometry keys) took the profile default, as null does in /2.
    first = write_run(
        project_tmp, "r1", cases=V1_CASES, plan={"schema": "r3-e2e-generation-plan/1"}
    )
    second = write_run(project_tmp, "r2")
    report = report_for(project_tmp, {"run_directory": first}, {"run_directory": second})
    assert len(report["groups"]) == 1 and report["groups"][0]["jobs"] == 6


def test_a_requested_geometry_is_bound_into_the_recorded_prompt_set_digest(
    project_tmp: Path,
) -> None:
    # The report's digest is the record a later comparison relies on, so it carries the
    # requested geometry itself, not only the equality check between runs.
    cases = [CASES[0] | {"aspect_ratio": "16:9"}, CASES[1] | {"size": "768x1024"}, *CASES[2:]]
    report = report_for(project_tmp, {"run_directory": write_run(project_tmp, "r1", cases=cases)})
    expected = json.dumps(
        [
            [
                item["case_id"],
                hashlib.sha256(item["prompt"].encode("utf-8")).hexdigest(),
                item["n"],
                item["generator_id"],
                item["seed"],
                item["allow_cloud"],
                *(
                    ()
                    if item["aspect_ratio"] is None and item["size"] is None
                    else ([item["aspect_ratio"], item["size"]],)
                ),
            ]
            for item in cases
        ],
        separators=(",", ":"),
    )
    assert report["prompt_set"]["sha256"] == hashlib.sha256(expected.encode("utf-8")).hexdigest()


@pytest.mark.parametrize(
    ("schema", "cases"),
    [
        ("r3-e2e-generation-plan/2", V1_CASES),
        ("r3-e2e-generation-plan/1", CASES),
        ("r3-e2e-generation-plan/2", [CASES[0] | {"aspect_ratio": 1}, *CASES[1:]]),
        ("r3-e2e-generation-plan/2", [CASES[0] | {"size": ["768x1024"]}, *CASES[1:]]),
        ("r3-e2e-generation-plan/3", CASES),
    ],
)
def test_a_generation_plan_with_keys_of_another_schema_is_refused(
    project_tmp: Path, schema: str, cases: list[dict[str, Any]]
) -> None:
    run = write_run(project_tmp, "r1", cases=cases, plan={"schema": schema})
    assert refusal(project_tmp, {"run_directory": run}) == "plan_invalid"


def test_an_edit_plan_with_generation_cases_is_refused(project_tmp: Path) -> None:
    run = write_edit_run(
        project_tmp, "r1", [row(item["case_id"], "completed") for item in CASES], cases=CASES
    )
    assert refusal(project_tmp, {"run_directory": run}) == "plan_invalid"


def test_one_runtime_digest_naming_two_methods_is_refused(project_tmp: Path) -> None:
    # Pre-mortem 1.2: a label that disagrees with its run's profile digest is not evidence.
    first = write_run(project_tmp, "r1")
    second = write_run(project_tmp, "r2", labels=methods(relative_count="unverified"))
    assert refusal(project_tmp, {"run_directory": first}, {"run_directory": second}) == (
        "method_label_conflict"
    )


def test_hardware_and_state_partition_the_groups(project_tmp: Path) -> None:
    # Pre-mortem 1.5 and 3.3: another GPU or a cold run is never pooled into a group.
    first = write_run(project_tmp, "r1")
    other_gpu = write_run(project_tmp, "r2", gpu=["NVIDIA GeForce RTX 4060, 8188 MiB, 570.86"])
    unknown_gpu = write_run(project_tmp, "r3", gpu=None)
    same = write_run(project_tmp, "r4")
    report = report_for(
        project_tmp,
        {"run_directory": first},
        {"run_directory": other_gpu},
        {"run_directory": unknown_gpu},
        {"run_directory": same},
        {"run_directory": write_run(project_tmp, "r5"), "state": "cold"},
    )
    groups = report["groups"]
    assert [len(item["runs"]) for item in groups] == [2, 1, 1, 1]
    assert [item["state"] for item in groups] == ["warm", "warm", "warm", "cold"]
    codes = {item["code"] for item in report["warnings"]}
    assert {"mixed_gpu", "mixed_state", "gpu_unknown"} <= codes


def test_other_differences_are_warned(project_tmp: Path) -> None:
    first = write_run(project_tmp, "r1")
    second = write_run(project_tmp, "r2", runtime=RUNTIME_B, deadline=600.0)
    report = report_for(project_tmp, {"run_directory": first}, {"run_directory": second})
    codes = {item["code"] for item in report["warnings"]}
    assert {"job_deadline_differs", "same_methods_different_config"} <= codes
    assert report["varying_labels"] == []


# --- R-218 false passes -----------------------------------------------------------------


def _r218_cases(count: int) -> list[dict[str, Any]]:
    return [
        {
            "case_id": f"case-{index}",
            "prompt": f"p{index}",
            "n": 1,
            "generator_id": None,
            "seed": index,
            "allow_cloud": False,
            "aspect_ratio": None,
            "size": None,
        }
        for index in range(count)
    ]


def test_r218_rates_use_the_automatic_pass_and_prompt_denominators(project_tmp: Path) -> None:
    # Pre-mortem 3.5: 100 prompts, 20 automatic passes of which 2 are unusable, 10
    # unverified, 70 failed: 10% per automatic pass, 2% per prompt.
    cases = _r218_cases(100)
    statuses = ["completed"] * 20 + ["completed_unverified"] * 10 + ["failed"] * 70
    rows = [row(item["case_id"], status) for item, status in zip(cases, statuses, strict=True)]
    labels = {f"case-{index}": "unusable" if index < 2 else "usable" for index in range(20)}
    directory = write_run(project_tmp, "r1", rows, cases=cases)
    report = report_for(
        project_tmp, {"run_directory": directory, "labels": write_labels(project_tmp, "r1", labels)}
    )
    false_pass = report["groups"][0]["false_pass"]
    assert false_pass["status"] == "measured"
    assert false_pass["auto_passed_scored"] == 20 and false_pass["false_passes"] == 2
    assert false_pass["rate_per_auto_pass"] == pytest.approx(0.10)
    assert false_pass["rate_per_prompt"] == pytest.approx(0.02)
    assert false_pass["upper_bound_per_auto_pass"] > 0.10
    # R-179: ``cannot_judge`` leaves both denominators.
    labels["case-5"] = "cannot_judge"
    labels["case-50"] = "cannot_judge"
    write_labels(project_tmp, "r1", labels)
    judged = report_for(project_tmp, {"run_directory": directory, "labels": "runs/labels/r1.json"})[
        "groups"
    ][0]["false_pass"]
    assert judged["auto_passed_scored"] == 19 and judged["prompts_scored"] == 98
    assert judged["cannot_judge"] == 2
    assert judged["rate_per_auto_pass"] == pytest.approx(2 / 19)


def test_a_false_pass_rate_is_never_inferred_without_every_label(project_tmp: Path) -> None:
    directory = write_run(project_tmp, "r1")
    unlabelled = report_for(project_tmp, {"run_directory": directory})["groups"][0]
    assert unlabelled["false_pass"] == {"status": "not_measured", "unlabelled_passes": 3}
    partial = write_labels(project_tmp, "r1", {"case-0": "usable", "case-1": "usable"})
    group = report_for(project_tmp, {"run_directory": directory, "labels": partial})["groups"][0]
    assert group["false_pass"] == {"status": "not_measured", "unlabelled_passes": 1}


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({"run_id": "another-run"}, "labels_run_mismatch"),
        ({"plan_sha256": "e" * 64}, "labels_run_mismatch"),
        ({"labels": {"case-9": "usable"}}, "labels_unknown_case"),
        ({"labels": {"case-0": "good"}}, "labels_invalid"),
        ({"schema": "method-comparison-labels/2"}, "labels_invalid"),
        ({"extra": True}, "labels_invalid"),
    ],
)
def test_labels_are_bound_to_their_own_run(
    project_tmp: Path, fields: dict[str, Any], code: str
) -> None:
    directory = write_run(project_tmp, "r1")
    labels = write_labels(project_tmp, "r1", {"case-0": "usable"}, **fields)
    assert refusal(project_tmp, {"run_directory": directory, "labels": labels}) == code


def test_labels_outside_the_approved_folders_are_refused(project_tmp: Path) -> None:
    directory = write_run(project_tmp, "r1")
    write_json(project_tmp / "configs" / "labels.json", {})
    for path in ("configs/labels.json", "../labels.json", "runs/labels/missing.json"):
        assert refusal(project_tmp, {"run_directory": directory, "labels": path}) == (
            "labels_path_refused"
        )


# --- run folder validation -------------------------------------------------------------------


def test_an_incomplete_run_is_refused(project_tmp: Path) -> None:
    directory = write_run(project_tmp, "r1", summary={"incomplete": {"error_class": "OSError"}})
    assert refusal(project_tmp, {"run_directory": directory}) == "run_incomplete"


def test_a_copied_run_folder_is_refused(project_tmp: Path) -> None:
    write_run(project_tmp, "r1")
    source = project_tmp / OUTPUT_ROOT / "r1"
    target = project_tmp / "runs" / "copied" / "r1"
    target.mkdir(parents=True)
    for name in ("environment.json", "plan.json", "run-summary.json"):
        (target / name).write_bytes((source / name).read_bytes())
    assert refusal(project_tmp, {"run_directory": "runs/copied/r1"}) == "run_directory_mismatch"


@pytest.mark.parametrize(
    "rows",
    [
        [row("case-0", "completed"), row("case-1", "completed")],
        [row("case-1", "completed"), row("case-0", "completed"), row("case-2", "completed")],
        [row("case-0", "completed")] * 3,
    ],
)
def test_every_planned_case_has_one_row_in_plan_order(
    project_tmp: Path, rows: list[dict[str, Any]]
) -> None:
    directory = write_run(project_tmp, "r1", rows)
    assert refusal(project_tmp, {"run_directory": directory}) == "summary_cases_mismatch"


@pytest.mark.parametrize(
    ("environment", "code"),
    [
        ({"methods": None}, "environment_methods_missing"),
        ({"methods": ["sam_cross_check"]}, "environment_methods_invalid"),
        ({"methods": methods(extra="x")}, "environment_methods_invalid"),
        (
            {"methods": {k: v for k, v in methods().items() if k != "count_reseed"}},
            "environment_methods_invalid",
        ),
        ({"methods": methods(count_reseed="")}, "environment_methods_invalid"),
        ({"methods": methods() | {"count_reseed": 2}}, "environment_methods_invalid"),
        ({"runtime_config_sha256": "A" * 64}, "environment_invalid"),
        ({"gpu": "H200"}, "environment_invalid"),
        ({"generation_service": {"mode": "remote"}}, "environment_invalid"),
        ({"generation_service": {"mode": "http"}}, "environment_profile_mismatch"),
        (
            {"generation_service": {"mode": "http", "profile_digest_match": False}},
            "environment_profile_mismatch",
        ),
    ],
)
def test_a_run_environment_must_name_its_methods_and_profile(
    project_tmp: Path, environment: dict[str, Any], code: str
) -> None:
    directory = write_run(project_tmp, "r1", environment=environment)
    assert refusal(project_tmp, {"run_directory": directory}) == code


def test_a_run_whose_methods_predate_decision_305_is_never_labelled_by_hand(
    project_tmp: Path,
) -> None:
    directory = write_run(project_tmp, "r1")
    path = project_tmp / directory / "environment.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    del document["methods"]
    path.write_text(json.dumps(document), encoding="utf-8")
    assert refusal(project_tmp, {"run_directory": directory}) == "environment_methods_missing"


def test_an_http_run_with_a_matching_profile_is_read(project_tmp: Path) -> None:
    service = {"mode": "http", "profile_digest_match": True}
    directory = write_run(project_tmp, "r1", service=service)
    assert report_for(project_tmp, {"run_directory": directory})["groups"][0]["jobs"] == 3


@pytest.mark.parametrize(
    ("name", "text", "code"),
    [
        ("run-summary.json", '{"run_id": "r1", "run_id": "r1", "cases": []}', "summary_invalid"),
        ("plan.json", '{"plan_sha256": NaN}', "plan_invalid"),
        ("environment.json", "[", "environment_invalid"),
    ],
)
def test_a_damaged_document_is_refused(project_tmp: Path, name: str, text: str, code: str) -> None:
    directory = write_run(project_tmp, "r1")
    (project_tmp / directory / name).write_text(text, encoding="utf-8")
    assert refusal(project_tmp, {"run_directory": directory}) == code


@pytest.mark.parametrize("missing", ["environment.json", "plan.json", "run-summary.json"])
def test_a_missing_document_is_refused(project_tmp: Path, missing: str) -> None:
    directory = write_run(project_tmp, "r1")
    (project_tmp / directory / missing).unlink()
    assert refusal(project_tmp, {"run_directory": directory}).endswith("_unreadable")


def test_a_run_outside_runs_is_refused(project_tmp: Path) -> None:
    write_json(project_tmp / "configs" / "r1" / "plan.json", {})
    for path in ("configs/r1", "runs/e2e/missing", "../runs/e2e/r1"):
        assert refusal(project_tmp, {"run_directory": path}) == "run_path_refused"


# --- the spec ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "fields",
    [
        {"latency_target_seconds": 0},
        {"latency_target_seconds": -1.0},
        {"latency_target_seconds": float("nan")},
        {"latency_target_seconds": float("inf")},
        {"latency_target_seconds": "40"},
        {"target_percentile": 0},
        {"target_percentile": 101},
        {"target_percentile": 90.0},
        {"target_percentile": True},
        {"small_n_threshold": 0},
        {"small_n_threshold": True},
        {"schema": "method-comparison-spec/2"},
        {"unknown": 1},
        {"runs": []},
        {"runs": "runs/e2e/r1"},
        {"runs": [{"run_directory": 1, "state": "warm", "labels": None}]},
        {"runs": [{"run_directory": "runs/e2e/r1", "state": "warm"}]},
    ],
)
def test_an_invalid_spec_is_refused(project_tmp: Path, fields: dict[str, Any]) -> None:
    directory = write_run(project_tmp, "r1")
    assert refusal(project_tmp, {"run_directory": directory}, **fields) == "spec_invalid"


def test_a_spec_naming_a_run_twice_or_a_bad_state_is_refused(project_tmp: Path) -> None:
    directory = write_run(project_tmp, "r1")
    assert refusal(project_tmp, {"run_directory": directory}, {"run_directory": directory}) == (
        "spec_duplicate_run"
    )
    assert refusal(project_tmp, {"run_directory": directory, "state": "hot"}) == "spec_invalid"


def test_a_spec_outside_configs_and_runs_is_refused(project_tmp: Path) -> None:
    write_json(project_tmp / "data" / "spec.json", {})
    with pytest.raises(ComparisonError) as caught:
        read_spec(ProjectPaths(project_tmp), "data/spec.json")
    assert caught.value.code == "spec_path_refused"


def test_the_tracked_spec_example_is_valid() -> None:
    spec, digest = read_spec(
        ProjectPaths(ROOT), "configs/evaluation/method-comparison-spec.example.json"
    )
    assert (spec.latency_target_seconds, spec.target_percentile) == (40.0, 95)
    assert len(digest) == 64 and all(item.run_directory.startswith("runs/") for item in spec.runs)


# --- the command line -------------------------------------------------------------------


def test_the_cli_writes_a_new_report_folder_once(
    project_tmp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    spec = write_spec(project_tmp, [{"run_directory": write_run(project_tmp, "r1")}])
    argv = ["--project-root", str(project_tmp), "--spec", spec, "--output", "runs/report-1"]
    assert cli.main(argv) == 0
    assert json.loads(capsys.readouterr().out) == {
        "status": "written",
        "output": "runs/report-1",
        "groups": 1,
    }
    report = json.loads((project_tmp / "runs/report-1/report.json").read_text(encoding="utf-8"))
    assert report["schema"] == REPORT_SCHEMA
    assert (project_tmp / "runs/report-1/report.md").read_text(encoding="utf-8").startswith("#")
    before = (project_tmp / "runs/report-1/report.json").read_bytes()
    assert cli.main(argv) == 2
    assert json.loads(capsys.readouterr().out) == {"status": "refused", "reason": "output_exists"}
    assert (project_tmp / "runs/report-1/report.json").read_bytes() == before


@pytest.mark.parametrize(
    ("output", "reason"),
    [("configs/report", "output_path_refused"), ("../x", "output_path_refused")],
)
def test_the_cli_refuses_an_output_outside_runs(
    project_tmp: Path, capsys: pytest.CaptureFixture[str], output: str, reason: str
) -> None:
    spec = write_spec(project_tmp, [{"run_directory": write_run(project_tmp, "r1")}])
    argv = ["--project-root", str(project_tmp), "--spec", spec, "--output", output]
    assert cli.main(argv) == 2
    assert json.loads(capsys.readouterr().out) == {"status": "refused", "reason": reason}
    assert not (project_tmp / "configs" / "report").exists()


def test_the_cli_reports_a_refused_comparison_by_code(
    project_tmp: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = write_run(project_tmp, "r1", summary={"incomplete": {"error_class": "OSError"}})
    spec = write_spec(project_tmp, [{"run_directory": directory}])
    argv = ["--project-root", str(project_tmp), "--spec", spec, "--output", "runs/report"]
    assert cli.main(argv) == 2
    assert json.loads(capsys.readouterr().out) == {"status": "refused", "reason": "run_incomplete"}
    assert not (project_tmp / "runs" / "report").exists()
    missing = ["--project-root", str(project_tmp / "absent"), "--spec", spec, "--output", "runs/r"]
    assert cli.main(missing) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "project_root_invalid"

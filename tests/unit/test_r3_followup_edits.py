"""CPU tests for the follow-up edit half of the generate+edit flow (decision 460, gap G13).

The edit driver's live run and the GPU preflight are labelled test doubles: nothing here starts a
model or a service. The tests prove how the first half's stored outcomes become the edit plan, that
a job without a verified deliverable stays in the denominator as ``generation_failed``, and that the
latency report compares generation plus follow-up seconds with the plan's flow target.

Fail-closed allowlist invariant: a follow-up edit source is a first-half job that (a) ended
``completed``, (b) names a deliverable file in its own case folder and (c) whose bytes hash to the
digest its record states. Every other record, including a missing, unreadable, truncated or
non-object one, is a ``generation_failed`` job; no source is guessed or substituted.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_r3_e2e_generation_driver import drv

from image_correction.followup_edit_plan import (
    FOLLOWUP_SCHEMA,
    FollowupPlanError,
    GenerationOutcome,
    build_edit_plan,
    followup_report,
    parse_followup_plan,
    read_generation_outcomes,
    require_generation_cases,
)

_REPOSITORY = Path(__file__).resolve().parents[2]
_EVALUATION = _REPOSITORY / "configs" / "evaluation"
_RUNNER = _REPOSITORY / "scripts" / "r3_e2e" / "run_followup_edits.py"
_REGISTERED = "r3-vast-generate-edit-followups.json"
_GENERATION = "r3-vast-generate-edit-plan.json"


def _load_runner() -> ModuleType:
    name = "r3_followup_runner_under_test"
    spec = importlib.util.spec_from_file_location(name, _RUNNER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


runner = _load_runner()


def _plan_document(**overrides: Any) -> dict[str, Any]:
    document = json.loads((_EVALUATION / _REGISTERED).read_text(encoding="utf-8"))
    document.update(overrides)
    return document


def _bytes(document: dict[str, Any]) -> bytes:
    return json.dumps(document, ensure_ascii=False).encode("utf-8")


def _small_plan(**overrides: Any) -> dict[str, Any]:
    document = _plan_document(
        cases=[
            {"case_id": "ge-a", "edit_prompt": "Add a plant."},
            {"case_id": "ge-b", "edit_prompt": "Đổi xe thành xe máy."},
            {"case_id": "ge-c", "edit_prompt": "Remove the bag."},
        ]
    )
    document.update(overrides)
    return document


# --- plan -------------------------------------------------------------------------------------


def test_the_registered_followup_plan_parses() -> None:
    plan = parse_followup_plan((_EVALUATION / _REGISTERED).read_bytes())
    assert len(plan.case_ids) == 30
    assert plan.raw["schema"] == FOLLOWUP_SCHEMA
    assert (plan.flow_target_seconds, plan.step_limit_seconds) == (40.0, 60.0)
    assert plan.prompts["ge-vn-04"] == "them mot cai den long phia sau"


def test_the_followup_plan_matches_the_generation_plan_cases() -> None:
    plan = parse_followup_plan((_EVALUATION / _REGISTERED).read_bytes())
    generation = json.loads((_EVALUATION / _GENERATION).read_text(encoding="utf-8"))
    require_generation_cases(plan, [case["case_id"] for case in generation["cases"]])


@pytest.mark.parametrize(
    "generation_ids",
    [
        ["ge-a", "ge-b"],
        ["ge-a", "ge-b", "ge-c", "ge-d"],
        ["ge-a", "ge-b", "ge-x"],
        ["ge-a", "ge-a", "ge-b"],
    ],
)
def test_the_followup_cases_must_equal_the_generation_cases(generation_ids: list[str]) -> None:
    plan = parse_followup_plan(_bytes(_small_plan()))
    with pytest.raises(FollowupPlanError) as error:
        require_generation_cases(plan, generation_ids)
    assert error.value.code == "followup_cases_differ_from_generation_plan"


def test_non_default_targets_load_and_a_missing_target_is_refused() -> None:
    plan = parse_followup_plan(_bytes(_small_plan(flow_target_seconds=25, step_limit_seconds=45.5)))
    assert (plan.flow_target_seconds, plan.step_limit_seconds) == (25.0, 45.5)
    document = _small_plan()
    del document["flow_target_seconds"]
    with pytest.raises(FollowupPlanError) as error:
        parse_followup_plan(_bytes(document))
    assert error.value.code == "followup_keys_invalid"


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"schema": "r3-e2e-followup-edit-plan/2"}, "followup_schema_unsupported"),
        ({"flow_target_seconds": 0}, "followup_flow_target_invalid"),
        ({"flow_target_seconds": -1}, "followup_flow_target_invalid"),
        ({"flow_target_seconds": True}, "followup_flow_target_invalid"),
        ({"flow_target_seconds": "40"}, "followup_flow_target_invalid"),
        ({"step_limit_seconds": 0}, "followup_step_limit_invalid"),
        ({"job_deadline_seconds": 0}, "followup_job_deadline_seconds_invalid"),
        ({"run_deadline_seconds": None}, "followup_run_deadline_seconds_invalid"),
        ({"inter_job_cooldown_seconds": -1}, "followup_inter_job_cooldown_seconds_invalid"),
        ({"provider_profile_id": " "}, "followup_provider_profile_id_invalid"),
        ({"generation_plan": ""}, "followup_generation_plan_invalid"),
        ({"output_root": 3}, "followup_output_root_invalid"),
        ({"registered_set": None}, "followup_registered_set_invalid"),
        ({"policy": []}, "followup_policy_invalid"),
        ({"cases": []}, "followup_cases_invalid"),
        ({"cases": "x"}, "followup_cases_invalid"),
        ({"cases": [{"case_id": "ge-a"}]}, "followup_case_keys_invalid"),
        (
            {"cases": [{"case_id": "ge-a", "edit_prompt": "x", "extra": 1}]},
            "followup_case_keys_invalid",
        ),
        ({"cases": [{"case_id": "GE A", "edit_prompt": "x"}]}, "followup_case_id_invalid"),
        ({"cases": [{"case_id": "ge-a", "edit_prompt": "  "}]}, "followup_prompt_invalid"),
        ({"cases": [{"case_id": "ge-a", "edit_prompt": 3}]}, "followup_prompt_invalid"),
        (
            {
                "cases": [
                    {"case_id": "ge-a", "edit_prompt": "x"},
                    {"case_id": "ge-a", "edit_prompt": "y"},
                ]
            },
            "followup_case_id_duplicate",
        ),
    ],
)
def test_the_followup_parser_refuses_each_invalid_field(
    overrides: dict[str, Any], code: str
) -> None:
    with pytest.raises(FollowupPlanError) as error:
        parse_followup_plan(_bytes(_small_plan(**overrides)))
    assert error.value.code == code


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"\xef\xbb\xbf{}", "followup_has_bom"),
        (b"\xff", "followup_not_utf8"),
        (b"{", "followup_not_json"),
        (b'{"a": NaN}', "followup_not_json"),
        pytest.param(b"[" * 65 + b"]" * 65, "followup_not_json", id="too-deep"),
        (b'{"a": 1, "a": 2}', "followup_duplicate_key"),
        (b"[]", "followup_keys_invalid"),
        (b'{"schema": "x"}', "followup_keys_invalid"),
    ],
)
def test_the_followup_parser_refuses_bad_bytes(data: bytes, code: str) -> None:
    with pytest.raises(FollowupPlanError) as error:
        parse_followup_plan(data)
    assert error.value.code == code


# --- first-half outcomes ----------------------------------------------------------------------

IMAGE = b"\x89PNG\r\n\x1a\n" + b"image-bytes"
IMAGE_SHA = hashlib.sha256(IMAGE).hexdigest()


def _generation_run(
    root: Path,
    records: dict[str, dict[str, Any] | bytes | None],
    files: dict[str, bytes] | None = None,
) -> Path:
    run_dir = root / "runs" / "gen" / "run-1"
    for case_id, record in records.items():
        case_dir = run_dir / case_id
        case_dir.mkdir(parents=True)
        if record is None:
            continue
        data = record if isinstance(record, bytes) else json.dumps(record).encode("utf-8")
        (case_dir / "terminal.json").write_bytes(data)
    for name, data in (files or {}).items():
        (run_dir / name).write_bytes(data)
    return run_dir


def _done(**overrides: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "status": "completed",
        "driver_wall_seconds": 21.5,
        "deliverable_file": "deliverable.png",
        "deliverable_sha256": IMAGE_SHA,
    }
    record.update(overrides)
    return record


def test_a_completed_job_with_a_matching_deliverable_is_usable(tmp_path: Path) -> None:
    run_dir = _generation_run(tmp_path, {"ge-a": _done()}, {"ge-a/deliverable.png": IMAGE})
    outcome = read_generation_outcomes(run_dir, tmp_path, ["ge-a"])["ge-a"]
    assert outcome.problem is None and outcome.seconds == 21.5
    assert outcome.deliverable_path == "runs/gen/run-1/ge-a/deliverable.png"
    assert outcome.deliverable_sha256 == IMAGE_SHA


@pytest.mark.parametrize(
    ("record", "files", "problem"),
    [
        (_done(status="failed"), {"deliverable.png": IMAGE}, "generation_not_completed"),
        (_done(status="needs_review"), {"deliverable.png": IMAGE}, "generation_not_completed"),
        (_done(status=None), {"deliverable.png": IMAGE}, "generation_not_completed"),
        (_done(deliverable_file=None), {"deliverable.png": IMAGE}, "deliverable_missing"),
        (_done(deliverable_file="../x.png"), {"deliverable.png": IMAGE}, "deliverable_missing"),
        (_done(deliverable_file="a\\b.png"), {"deliverable.png": IMAGE}, "deliverable_missing"),
        (_done(deliverable_sha256="zz"), {"deliverable.png": IMAGE}, "deliverable_missing"),
        (
            _done(deliverable_sha256="0" * 64),
            {"deliverable.png": IMAGE},
            "deliverable_digest_mismatch",
        ),
        (_done(), {}, "deliverable_unreadable"),
        (_done(), {"deliverable.png": b""}, "deliverable_unreadable"),
        (_done(), {"deliverable.png": IMAGE + b"x"}, "deliverable_digest_mismatch"),
        (b"[]", {}, "generation_record_not_json"),
        (b"{", {}, "generation_record_not_json"),
        pytest.param(b"[" * 65 + b"]" * 65, {}, "generation_record_not_json", id="too-deep"),
        (b"\xff", {}, "generation_record_not_json"),
        (None, {}, "generation_record_unreadable"),
    ],
)
def test_every_other_first_half_record_is_a_generation_failure(
    tmp_path: Path, record: Any, files: dict[str, bytes], problem: str
) -> None:
    run_dir = _generation_run(
        tmp_path, {"ge-a": record}, {f"ge-a/{name}": data for name, data in files.items()}
    )
    outcome = read_generation_outcomes(run_dir, tmp_path, ["ge-a"])["ge-a"]
    assert outcome.problem == problem
    assert outcome.deliverable_path is None and outcome.deliverable_sha256 is None


def test_a_job_without_a_case_folder_is_a_generation_failure(tmp_path: Path) -> None:
    run_dir = _generation_run(tmp_path, {})
    outcome = read_generation_outcomes(run_dir, tmp_path, ["ge-gone"])["ge-gone"]
    assert outcome.status == "no_record" and outcome.problem == "generation_record_unreadable"


# --- edit plan --------------------------------------------------------------------------------


def _outcome(
    case_id: str, *, usable: bool = True, seconds: float | None = 20.0
) -> GenerationOutcome:
    return GenerationOutcome(
        case_id,
        "completed" if usable else "failed",
        seconds,
        f"runs/gen/run-1/{case_id}/deliverable.png" if usable else None,
        IMAGE_SHA if usable else None,
        None if usable else "generation_not_completed",
    )


def test_the_edit_plan_has_only_the_usable_jobs_in_plan_order_and_parses() -> None:
    plan = parse_followup_plan(_bytes(_small_plan()))
    outcomes = {
        "ge-a": _outcome("ge-a"),
        "ge-b": _outcome("ge-b", usable=False),
        "ge-c": _outcome("ge-c"),
    }
    document = build_edit_plan(plan, outcomes)
    assert document is not None
    assert [case["case_id"] for case in document["cases"]] == ["ge-a", "ge-c"]
    assert document["cases"][0] == {
        "case_id": "ge-a",
        "prompt": "Add a plant.",
        "source_image": "runs/gen/run-1/ge-a/deliverable.png",
        "source_sha256": IMAGE_SHA,
    }
    parsed = drv.parse_plan(document)
    assert parsed.edit is not None
    assert parsed.edit.provider_profile_id == plan.raw["provider_profile_id"]
    assert parsed.inter_job_cooldown_seconds == plan.raw["inter_job_cooldown_seconds"]
    assert "flow_target_seconds" not in document and "generation_plan" not in document


def test_no_usable_job_means_no_edit_plan() -> None:
    plan = parse_followup_plan(_bytes(_small_plan()))
    outcomes = {case_id: _outcome(case_id, usable=False) for case_id in plan.case_ids}
    assert build_edit_plan(plan, outcomes) is None


def test_the_real_followup_plan_builds_a_parsable_edit_plan() -> None:
    plan = parse_followup_plan((_EVALUATION / _REGISTERED).read_bytes())
    document = build_edit_plan(plan, {case_id: _outcome(case_id) for case_id in plan.case_ids})
    assert document is not None and len(document["cases"]) == 30
    parsed = drv.parse_plan(document)
    assert parsed.edit is not None
    assert parsed.edit.provider_profile_id == "flux2-klein-images-edit"


# --- report -----------------------------------------------------------------------------------


def test_the_report_compares_generation_plus_followup_with_the_flow_target() -> None:
    plan = parse_followup_plan(_bytes(_small_plan(flow_target_seconds=40, step_limit_seconds=30)))
    outcomes = {
        "ge-a": _outcome("ge-a", seconds=25),
        "ge-b": _outcome("ge-b", usable=False, seconds=None),
        "ge-c": _outcome("ge-c", seconds=25),
    }
    edits = {
        "ge-a": {"status": "completed", "driver_wall_seconds": 15},
        "ge-c": {"status": "completed", "driver_wall_seconds": 15.5},
    }
    report = followup_report(plan, outcomes, edits)
    rows = {row["case_id"]: row for row in report["rows"]}
    assert rows["ge-a"]["total_seconds"] == 40 and rows["ge-a"]["within_flow_target"] is True
    assert rows["ge-c"]["total_seconds"] == 40.5 and rows["ge-c"]["within_flow_target"] is False
    assert rows["ge-a"]["within_step_limit"] is True
    assert rows["ge-b"]["verdict"] == "generation_failed" and rows["ge-b"]["total_seconds"] is None
    assert (report["jobs"], report["completed"], report["generation_failed"]) == (3, 2, 1)
    assert report["within_flow_target"] == 1


def test_a_step_over_the_step_limit_is_reported_even_inside_the_flow_target() -> None:
    plan = parse_followup_plan(_bytes(_small_plan(flow_target_seconds=500, step_limit_seconds=30)))
    report = followup_report(
        plan,
        {"ge-a": _outcome("ge-a", seconds=31), "ge-b": _outcome("ge-b"), "ge-c": _outcome("ge-c")},
        {"ge-a": {"status": "completed", "driver_wall_seconds": 5}},
    )
    row = report["rows"][0]
    assert row["within_flow_target"] is True and row["within_step_limit"] is False
    assert [r["verdict"] for r in report["rows"]] == ["completed", "edit_not_run", "edit_not_run"]


@given(
    statuses=st.lists(
        st.sampled_from(["completed", "failed", "missing", "no_generation"]), min_size=3, max_size=3
    )
)
def test_every_job_is_counted_in_exactly_one_report_bucket(statuses: list[str]) -> None:
    plan = parse_followup_plan(_bytes(_small_plan()))
    outcomes = {
        case_id: _outcome(case_id, usable=status != "no_generation")
        for case_id, status in zip(plan.case_ids, statuses, strict=True)
    }
    edits = {
        case_id: {"status": status, "driver_wall_seconds": 3}
        for case_id, status in zip(plan.case_ids, statuses, strict=True)
        if status in {"completed", "failed"} and outcomes[case_id].problem is None
    }
    report = followup_report(plan, outcomes, edits)
    assert report["completed"] + report["generation_failed"] + report["edit_not_completed"] == 3
    assert report["completed"] == statuses.count("completed")
    assert report["generation_failed"] == statuses.count("no_generation")


# --- runner -----------------------------------------------------------------------------------


def _runner_project(root: Path, *, complete: tuple[str, ...] = ("ge-a", "ge-b", "ge-c")) -> None:
    (root / "configs").mkdir(parents=True)
    generation = json.loads((_EVALUATION / _GENERATION).read_text(encoding="utf-8"))
    generation["cases"] = generation["cases"][:3]
    for case, case_id in zip(generation["cases"], ("ge-a", "ge-b", "ge-c"), strict=True):
        case["case_id"] = case_id
    generation["output_root"] = "runs/gen"
    (root / "configs" / _GENERATION).write_text(json.dumps(generation), encoding="utf-8")
    plan = _small_plan(generation_plan=f"configs/{_GENERATION}", output_root="runs/followups")
    (root / "configs" / _REGISTERED).write_text(
        json.dumps(plan, ensure_ascii=False), encoding="utf-8"
    )
    run_dir = root / "runs" / "gen" / "run-1"
    for case_id in ("ge-a", "ge-b", "ge-c"):
        (run_dir / case_id).mkdir(parents=True)
        if case_id in complete:
            (run_dir / case_id / "deliverable.png").write_bytes(IMAGE)
            (run_dir / case_id / "terminal.json").write_text(json.dumps(_done()), encoding="utf-8")
        else:
            (run_dir / case_id / "terminal.json").write_text(
                json.dumps({"status": "failed", "driver_wall_seconds": 4}), encoding="utf-8"
            )


def test_prepare_writes_the_bound_edit_plan_and_the_driver_accepts_it(tmp_path: Path) -> None:
    _runner_project(tmp_path, complete=("ge-a", "ge-c"))
    from image_correction.paths import ProjectPaths

    paths = ProjectPaths(tmp_path)
    plan, outcomes, bound = runner.prepare(paths, Path(f"configs/{_REGISTERED}"), "run-1", "fu-1")
    assert bound is not None and bound == tmp_path / "runs" / "followups" / "fu-1.plan.json"
    assert outcomes["ge-b"].problem == "generation_not_completed"
    edit_plan, _ = drv.read_plan(paths, bound.relative_to(tmp_path))
    assert [case.case_id for case in edit_plan.cases] == ["ge-a", "ge-c"]
    assert {case.source_sha256 for case in edit_plan.cases} == {IMAGE_SHA}
    assert plan.case_ids == ("ge-a", "ge-b", "ge-c")
    with pytest.raises(runner.FollowupError) as error:
        runner.prepare(paths, Path(f"configs/{_REGISTERED}"), "run-1", "fu-1")
    assert error.value.code == "bound_plan_exists"


@pytest.mark.parametrize(
    ("generation_run", "code"),
    [
        ("missing", "generation_run_missing"),
        ("../gen", "run_id_invalid"),
        ("..", "run_id_invalid"),
        ("a/b", "run_id_invalid"),
        ("", "run_id_invalid"),
    ],
)
def test_prepare_refuses_a_missing_generation_run(
    tmp_path: Path, generation_run: str, code: str
) -> None:
    _runner_project(tmp_path)
    from image_correction.paths import ProjectPaths

    with pytest.raises(runner.FollowupError) as error:
        runner.prepare(
            ProjectPaths(tmp_path), Path(f"configs/{_REGISTERED}"), generation_run, "fu-1"
        )
    assert error.value.code == code


def test_prepare_refuses_the_unfrozen_proposal_name_and_an_edit_generation_plan(
    tmp_path: Path,
) -> None:
    _runner_project(tmp_path)
    from image_correction.paths import ProjectPaths

    paths = ProjectPaths(tmp_path)
    with pytest.raises(runner.FollowupError) as error:
        runner.prepare(paths, Path("configs/x.proposal-unfrozen.json"), "run-1", "fu-1")
    assert error.value.code == "plan_unfrozen_proposal"
    plan = json.loads((tmp_path / "configs" / _REGISTERED).read_text(encoding="utf-8"))
    plan["generation_plan"] = "configs/r3-vast-edit-plan.json"
    (tmp_path / "configs" / "r3-vast-edit-plan.json").write_bytes(
        (_EVALUATION / "r3-vast-edit-plan.json").read_bytes()
    )
    (tmp_path / "configs" / "f2.json").write_text(json.dumps(plan), encoding="utf-8")
    with pytest.raises(runner.FollowupError) as error:
        runner.prepare(paths, Path("configs/f2.json"), "run-1", "fu-1")
    assert error.value.code == "generation_plan_plan_source_digest_unset"


def test_prepare_refuses_followup_cases_that_differ_from_the_generation_plan(
    tmp_path: Path,
) -> None:
    _runner_project(tmp_path)
    from image_correction.paths import ProjectPaths

    plan = json.loads((tmp_path / "configs" / _REGISTERED).read_text(encoding="utf-8"))
    plan["cases"] = plan["cases"][:2]
    (tmp_path / "configs" / "f2.json").write_text(
        json.dumps(plan, ensure_ascii=False), encoding="utf-8"
    )
    with pytest.raises(runner.FollowupError) as error:
        runner.prepare(ProjectPaths(tmp_path), Path("configs/f2.json"), "run-1", "fu-1")
    assert error.value.code == "followup_cases_differ_from_generation_plan"


_GATE = "configs/evaluation/r3-verdict-gate.example.yaml"


class _Driver:
    """Labelled double for the edit driver's live run: writes the edit evidence of each job."""

    E2EError = drv.E2EError
    read_plan = staticmethod(drv.read_plan)

    def __init__(self, root: Path, seconds: dict[str, float], status: str = "completed") -> None:
        self.root, self.seconds, self.status = root, seconds, status
        self.plans: list[Path] = []
        self.gates: list[dict[str, Any]] = []
        self.gate_refusal: str | None = None

    def verdict_gate_refusal(self, paths: Any, gate: Path, **kwargs: Any) -> None:
        """Records the gate call (the gate has its own tests); can be told to refuse."""

        self.gates.append({"gate": gate, **kwargs})
        if self.gate_refusal is not None:
            raise self.E2EError(self.gate_refusal)

    async def run_live(self, **kwargs: Any) -> tuple[int, dict[str, Any]]:
        assert kwargs["gpu_probe_timeout_seconds"] == 23.5
        plan_path = kwargs["plan_path"]
        self.plans.append(plan_path)
        document = json.loads((self.root / plan_path).read_text(encoding="utf-8"))
        for case in document["cases"]:
            case_dir = self.root / document["output_root"] / kwargs["run_id"] / case["case_id"]
            case_dir.mkdir(parents=True)
            (case_dir / "terminal.json").write_text(
                json.dumps(
                    {"status": self.status, "driver_wall_seconds": self.seconds[case["case_id"]]}
                ),
                encoding="utf-8",
            )
        return 0, {}


def _run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, double: _Driver, refused: Any = None
) -> int:
    monkeypatch.setattr(runner, "_driver", lambda: double)
    monkeypatch.setattr(runner, "enforce_preflight", lambda *args, **kwargs: refused)
    return int(
        runner.main(
            [
                "--project-root",
                str(tmp_path),
                "--config",
                "configs/x.yaml",
                "--gpu-probe-timeout-seconds",
                "23.5",
                "--plan",
                f"configs/{_REGISTERED}",
                "--generation-run",
                "run-1",
                "--run-id",
                "fu-1",
                "--preflight-profile",
                "configs/preflight/none.yaml",
                "--verdict-gate",
                _GATE,
                "--confirm-live",
            ]
        )
    )


def _project_with_profile(tmp_path: Path, **kwargs: Any) -> None:
    _runner_project(tmp_path, **kwargs)
    (tmp_path / "configs" / "x.yaml").write_text("x: 1\n", encoding="utf-8")


def test_a_full_followup_run_writes_the_report_and_exits_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _project_with_profile(tmp_path)
    double = _Driver(tmp_path, {"ge-a": 10.0, "ge-b": 12.0, "ge-c": 30.0})
    assert _run(tmp_path, monkeypatch, double) == 0
    summary = json.loads(capsys.readouterr().out)
    assert (summary["jobs"], summary["completed"], summary["within_flow_target"]) == (3, 3, 2)
    report = json.loads(
        (tmp_path / "runs/followups/fu-1.followup-report.json").read_text(encoding="utf-8")
    )
    rows = {row["case_id"]: row for row in report["rows"]}
    assert rows["ge-a"]["total_seconds"] == 31.5 and rows["ge-c"]["within_flow_target"] is False
    assert report["generation_run"] == "run-1" and report["edit_driver_exit_code"] == 0
    assert double.plans == [Path("runs/followups/fu-1.plan.json")]


def test_a_failed_generation_keeps_its_job_and_the_run_exits_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _project_with_profile(tmp_path, complete=("ge-a", "ge-c"))
    double = _Driver(tmp_path, {"ge-a": 10.0, "ge-c": 10.0})
    assert _run(tmp_path, monkeypatch, double) == 1
    summary = json.loads(capsys.readouterr().out)
    assert (summary["jobs"], summary["completed"], summary["generation_failed"]) == (3, 2, 1)


def test_no_usable_generation_never_starts_the_edit_driver(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _project_with_profile(tmp_path, complete=())
    double = _Driver(tmp_path, {})
    assert _run(tmp_path, monkeypatch, double) == 1
    assert double.plans == []
    assert json.loads(capsys.readouterr().out)["generation_failed"] == 3


def test_a_driver_edit_that_did_not_complete_is_not_a_completed_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _project_with_profile(tmp_path)
    double = _Driver(tmp_path, {"ge-a": 1.0, "ge-b": 1.0, "ge-c": 1.0}, status="failed")
    assert _run(tmp_path, monkeypatch, double) == 1
    summary = json.loads(capsys.readouterr().out)
    assert (summary["completed"], summary["edit_not_completed"]) == (0, 3)


def test_a_refused_preflight_stops_before_the_driver(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _project_with_profile(tmp_path)
    double = _Driver(tmp_path, {})
    assert _run(tmp_path, monkeypatch, double, refused=object()) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "gpu_preflight_failed"
    assert double.plans == []


def test_the_runner_needs_confirm_live(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = runner.main(
        [
            "--project-root",
            str(tmp_path),
            "--config",
            "configs/x.yaml",
            "--gpu-probe-timeout-seconds",
            "23.5",
            "--plan",
            f"configs/{_REGISTERED}",
            "--generation-run",
            "run-1",
            "--preflight-profile",
            "configs/preflight/none.yaml",
            "--verdict-gate",
            _GATE,
        ]
    )
    assert code == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "confirm_live_required"

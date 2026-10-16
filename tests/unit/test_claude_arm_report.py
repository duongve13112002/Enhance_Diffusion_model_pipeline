"""Evidence labelling of the Haiku VLM arm: run summary, label page, unblinder, registration.

Pre-mortem catalogue ``.tmp/agy-work/haiku-arm-pm/REVIEW.md`` (decision 130), class 5 (evidence
labels and pooling). Offline: the generation service is the driver test's labelled double, the
label-page environment is its tiny synthetic dataset, and the Claude ledger is the real SQLite
ledger under the test's project directory. Nothing here is live evidence.
Invariant under test: one run is one arm; an arm is reported on its own and never pooled with
another; a failed arm job stays in its arm's denominator; a case without a label is legacy.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from image_correction.claude_arm_manifest import parse_arm_job_manifest
from image_correction.claude_settings import ClaudePrimaryVlmArm
from image_correction.paths import ProjectPathError, ProjectPaths
from image_correction.vlm_arm import (
    ARM_DEFAULT_ROUTE,
    ARM_HAIKU_BANNER,
    ARM_HAIKU_PRIMARY,
    ARM_LABELS,
    ARM_UNLABELLED,
    VlmArm,
)
from tests.unit.claude_fixtures import ROOT
from tests.unit.test_claude_arm_ledger import admission, reserve
from tests.unit.test_claude_escalation import ledger_at
from tests.unit.test_e2e_label_tooling import (
    _create_synthetic_environment,
    _unblind_mod,
    generate_label_page,
    unblind_and_evaluate,
)
from tests.unit.test_r3_e2e_generation_driver import (
    _MOMENT,
    FakeClock,
    FakeCounter,
    FakeScript,
    FakeService,
    _completed_record,
    _plan_dict,
    _read,
    _State,
    drv,
)

SEED = 20261008
HAIKU = VlmArm(
    ARM_HAIKU_PRIMARY,
    "412",
    "haiku-test-arm",
    40,
    (("merged_vlm", "claude-api", "claude-haiku-5-5"),),
)
DEFAULT = VlmArm(ARM_DEFAULT_ROUTE, None, None, None, (("planner", "profile_vlm", None),))


# ----------------------------------------------------------------------------- the run summary


def run_arm(
    tmp_path: Path,
    service: FakeService,
    vlm_arm: VlmArm | None,
    *,
    claude: FakeCounter | None = None,
) -> tuple[int, dict[str, Any]]:
    clock = FakeClock()
    code, summary = asyncio.run(
        drv.run_plan(
            drv.parse_plan(_plan_dict()),
            paths=ProjectPaths(tmp_path),
            service=service,
            claude=claude,
            run_id="run-1",
            environment={"python": "test"},
            plan_sha256="c" * 64,
            clock=clock,
            sleep=clock.sleep,
            now=lambda: _MOMENT,
            vlm_arm=vlm_arm,
        )
    )
    return code, summary


def completed(*prompts: str) -> FakeService:
    return FakeService(
        {prompt: FakeScript([_State.GENERATING, _State.COMPLETED]) for prompt in prompts}
    )


def attributed(provider: str) -> dict[str, Any]:
    record = _completed_record()
    record["planner_attribution"] = {
        "planner_provider": provider,
        "attempt_sequence": [],
        "reason_code": None,
        "untrusted_cause": None,
    }
    return record


def test_a_haiku_run_writes_its_arm_beside_the_environment_and_stamps_every_row(
    tmp_path: Path,
) -> None:
    code, summary = run_arm(tmp_path, completed("prompt a", "prompt b"), HAIKU)

    assert code == 0 and summary["arm_conflicts"] == 0
    run_dir = tmp_path / "runs/e2e-test/run-1"
    assert _read(run_dir / "vlm-arm.json") == HAIKU.as_record()
    assert summary["vlm_arm"] == HAIKU.as_record()
    assert summary["vlm_arm"]["banner"] == ARM_HAIKU_BANNER
    assert {row["vlm_arm"] for row in summary["cases"]} == {ARM_HAIKU_PRIMARY}
    assert _read(run_dir / "run-summary.json")["vlm_arm"]["arm"] == ARM_HAIKU_PRIMARY


def test_a_run_without_a_label_is_legacy_never_an_arm(tmp_path: Path) -> None:
    code, summary = run_arm(tmp_path, completed("prompt a", "prompt b"), None)

    assert code == 0
    assert summary["vlm_arm"] == {"arm": ARM_UNLABELLED}
    assert {row["vlm_arm"] for row in summary["cases"]} == {ARM_UNLABELLED}
    assert not (tmp_path / "runs/e2e-test/run-1/vlm-arm.json").exists()


def test_a_default_route_run_is_labelled_and_makes_no_haiku_claim(tmp_path: Path) -> None:
    service = FakeService(
        {
            "prompt a": FakeScript([_State.COMPLETED], attributed("claude_haiku")),
            "prompt b": FakeScript([_State.COMPLETED], attributed("local")),
        }
    )

    code, summary = run_arm(tmp_path, service, DEFAULT)

    assert code == 0 and summary["arm_conflicts"] == 0
    assert {row["vlm_arm"] for row in summary["cases"]} == {ARM_DEFAULT_ROUTE}


def test_a_haiku_job_authored_by_the_local_planner_is_a_conflict_and_fails_the_run(
    tmp_path: Path,
) -> None:
    service = FakeService(
        {
            "prompt a": FakeScript([_State.COMPLETED], attributed("claude_haiku")),
            "prompt b": FakeScript([_State.COMPLETED], attributed("local")),
        }
    )

    code, summary = run_arm(tmp_path, service, HAIKU)

    assert code == 1 and summary["arm_conflicts"] == 1
    rows = {row["case_id"]: row for row in summary["cases"]}
    assert "vlm_arm_conflict" not in rows["e2e-a"]
    assert rows["e2e-b"]["vlm_arm_conflict"] == "planner_not_claude"


def test_a_failed_arm_job_stays_in_the_denominator(tmp_path: Path) -> None:
    service = FakeService(
        {
            "prompt a": FakeScript([_State.COMPLETED]),
            "prompt b": FakeScript([_State.FAILED], {}, reason="claude_arm_window_exhausted"),
        }
    )

    code, summary = run_arm(tmp_path, service, HAIKU)

    assert code == 1
    assert (summary["cases_total"], summary["cases_completed"]) == (2, 1)
    assert [row["vlm_arm"] for row in summary["cases"]] == [ARM_HAIKU_PRIMARY] * 2


def test_a_row_of_another_arm_never_joins_a_summary() -> None:
    plan = drv.parse_plan(_plan_dict())
    rows = [
        {"case_id": "e2e-a", "status": "completed", "vlm_arm": ARM_HAIKU_PRIMARY},
        {"case_id": "e2e-b", "status": "completed", "vlm_arm": ARM_DEFAULT_ROUTE},
    ]

    with pytest.raises(drv.E2EError, match="run_mixed_arms"):
        drv._summary(
            plan,
            run_id="r",
            started="s",
            finished="f",
            wall=1.0,
            totals=drv._Totals(),
            rows=rows,
            claude_before={},
            claude_after={},
            vlm_arm=HAIKU,
        )


def test_the_counter_reads_the_arm_window_of_the_decision(project_tmp: Path) -> None:
    store = ledger_at(project_tmp)
    counter = drv.ClaudeLedgerCounter(store, None, "412")
    assert counter.snapshot()["arm_window_used"] == 0
    assert "arm_window_ceiling" not in counter.snapshot()

    reserve(store, 0, admission(ceiling=7))

    snapshot = counter.snapshot()
    assert (snapshot["arm_window_used"], snapshot["arm_window_ceiling"]) == (1, 7)
    assert "arm_window_used" not in drv.ClaudeLedgerCounter(store).snapshot()


# ----------------------------------------------------------------------------- the unblinder


def labelled_environment(
    tmp_path: Path, arms: dict[int, str | None], *, roles: Any = None
) -> dict[str, Any]:
    """The tiny synthetic dataset with ``vlm_arm`` (and ``vlm_roles``) on the given cases."""

    env = _create_synthetic_environment(tmp_path)
    for index, label in arms.items():
        identity = env["manifest_cases"][index - 1]["hidden_arm_identity"]
        if label is not None:
            identity["vlm_arm"] = label
        if roles is not None:
            identity["vlm_roles"] = roles
    env["manifest_file"].write_text(json.dumps(env["manifest_cases"]), encoding="utf-8")
    return env


def unblind(
    env: dict[str, Any], *, usable: dict[int, str] | None = None
) -> tuple[dict[str, Any], str]:
    """Generate the page, rate every case satisfied, and unblind; ``usable`` overrides per case."""

    output_dir = env["root_dir"] / "label_page"
    _, key_path = generate_label_page(
        manifest_path=env["manifest_file"],
        seed=SEED,
        output_dir=output_dir,
        key_dir=output_dir.parent / (output_dir.name + "_keys"),
        page_version="1.0.0",
        root_dir=env["root_dir"],
    )
    key = json.loads(key_path.read_text(encoding="utf-8"))
    responses = []
    for index in range(1, 51):
        case_id = f"e2e-{index:03d}"
        final = (usable or {}).get(index, "usable")
        good = {"requirements": ["satisfied"] * 3, "artefact": "none", "usable": "usable"}
        end = {**good, "usable": final}
        first_is_generation = key["ab_assignment"][case_id]["A"] == "generation"
        responses.append(
            {
                "case_id": case_id,
                "ratings_a": good if first_is_generation else end,
                "ratings_b": end if first_is_generation else good,
                "exterior_preservation": (
                    "not_applicable"
                    if env["prompts_cases"][index - 1]["preferred_edit_scope"] == "global"
                    else "preserved"
                ),
                "notes": "",
            }
        )
    export = env["root_dir"] / "export.json"
    export.write_text(
        json.dumps(
            {
                "page_version": "1.0.0",
                "seed": SEED,
                "timestamp": "2026-10-08T12:00:00Z",
                "rater_id": "test_user",
                "responses": responses,
            }
        ),
        encoding="utf-8",
    )
    return unblind_and_evaluate(
        ratings_path=export,
        blinding_key_path=key_path,
        prompts_path=env["prompts_file"],
        output_json_path=env["root_dir"] / "out.json",
        output_report_path=env["root_dir"] / "out.md",
        root_dir=env["root_dir"],
    )


def test_two_arms_are_evaluated_apart_and_never_pooled(tmp_path: Path) -> None:
    arms: dict[int, str | None] = {
        **dict.fromkeys(range(1, 26), ARM_HAIKU_PRIMARY),
        **dict.fromkeys(range(26, 51), ARM_DEFAULT_ROUTE),
    }
    # Every Haiku case ends unusable and every default case usable: a pooled rate would be 50%.
    env = labelled_environment(tmp_path, arms)

    payload, report = unblind(env, usable=dict.fromkeys(range(1, 26), "unusable"))

    assert "metrics" not in payload
    assert set(payload["arms"]) == {ARM_HAIKU_PRIMARY, ARM_DEFAULT_ROUTE}
    haiku = payload["arms"][ARM_HAIKU_PRIMARY]
    other = payload["arms"][ARM_DEFAULT_ROUTE]
    assert (haiku["n_cases"], other["n_cases"]) == (25, 25)
    assert (haiku["exploratory"], other["exploratory"]) == (True, False)
    assert haiku["metrics"]["r_usable_e2e"]["k"] == 0
    assert other["metrics"]["r_usable_e2e"]["k"] == 25
    assert report.count(ARM_HAIKU_BANNER) == 1
    assert "no pooled rate is computed" in report
    assert "no R-261 qualification is asserted" in report
    # The banner sits inside the Haiku section only, never in the default route's.
    haiku_start = report.index("# Arm: haiku_primary")
    default_start = report.index("# Arm: default_route")
    banner = report.index(ARM_HAIKU_BANNER)
    assert (haiku_start < banner < default_start) or (default_start < haiku_start < banner)


def test_the_haiku_section_is_not_labelled_as_qwen_evidence(tmp_path: Path) -> None:
    env = labelled_environment(tmp_path, dict.fromkeys(range(1, 51), ARM_HAIKU_PRIMARY))

    payload, report = unblind(env)

    assert set(payload["arms"]) == {ARM_HAIKU_PRIMARY}
    assert "not Qwen 2B evidence" in report
    assert "Qwen 2B qualification" not in report


def test_labelled_and_legacy_cases_stay_in_separate_sections(tmp_path: Path) -> None:
    env = labelled_environment(tmp_path, dict.fromkeys(range(1, 11), ARM_HAIKU_PRIMARY))

    payload, report = unblind(env)

    assert set(payload["arms"]) == {ARM_HAIKU_PRIMARY, ARM_UNLABELLED}
    assert payload["arms"][ARM_HAIKU_PRIMARY]["n_cases"] == 10
    assert payload["arms"][ARM_UNLABELLED]["n_cases"] == 40
    assert "Unlabelled legacy evidence" in report and "metrics" not in payload


def test_all_legacy_evidence_keeps_the_legacy_report_unchanged(tmp_path: Path) -> None:
    payload, report = unblind(labelled_environment(tmp_path, {}))

    assert "arms" not in payload and payload["metrics"]["r_usable_e2e"]["n"] == 50
    assert report.startswith("# R3-E2E Quality Acceptance Audit Report\n")
    assert ARM_HAIKU_BANNER not in report


def test_a_run_of_the_default_route_alone_is_reported_as_that_arm(tmp_path: Path) -> None:
    payload, report = unblind(
        labelled_environment(tmp_path, dict.fromkeys(range(1, 51), ARM_DEFAULT_ROUTE))
    )

    assert set(payload["arms"]) == {ARM_DEFAULT_ROUTE}
    assert ARM_HAIKU_BANNER not in report and "# Arm: default_route" in report


def test_the_arm_label_is_never_shown_to_the_rater(tmp_path: Path) -> None:
    env = labelled_environment(tmp_path, dict.fromkeys(range(1, 51), ARM_HAIKU_PRIMARY))
    html_path, _ = generate_label_page(
        manifest_path=env["manifest_file"],
        seed=SEED,
        output_dir=env["root_dir"] / "page",
        key_dir=env["root_dir"] / "page_keys",
        page_version="1.0.0",
        root_dir=env["root_dir"],
    )

    html = html_path.read_text(encoding="utf-8").lower()
    assert "haiku" not in html and "vlm_arm" not in html and "decision 412" not in html


ROLES = [
    {"role": "merged_vlm", "provider": "claude-api", "model": "claude-haiku-5-5"},
    {"role": "verification", "provider": "local_vlm", "model": None},
]


def test_the_haiku_section_prints_the_role_to_provider_table(tmp_path: Path) -> None:
    # Only the merged call moves: the table keeps a run from being read as an all-cloud pipeline.
    env = labelled_environment(
        tmp_path, dict.fromkeys(range(1, 51), ARM_HAIKU_PRIMARY), roles=ROLES
    )

    payload, report = unblind(env)

    assert payload["arms"][ARM_HAIKU_PRIMARY]["roles"] == ROLES
    assert "| VLM role | Provider | Model |" in report
    assert "| merged_vlm | claude-api | claude-haiku-5-5 |" in report
    assert "| verification | local_vlm | n/a |" in report


def test_a_haiku_section_without_a_recorded_table_says_so(tmp_path: Path) -> None:
    payload, report = unblind(
        labelled_environment(tmp_path, dict.fromkeys(range(1, 51), ARM_HAIKU_PRIMARY))
    )

    assert payload["arms"][ARM_HAIKU_PRIMARY]["roles"] is None
    assert "Role-to-provider table**: not recorded" in report


def test_the_role_table_is_never_hidden_from_the_key_or_shown_to_the_rater(
    tmp_path: Path,
) -> None:
    env = labelled_environment(
        tmp_path, dict.fromkeys(range(1, 51), ARM_HAIKU_PRIMARY), roles=ROLES
    )
    html_path, key_path = generate_label_page(
        manifest_path=env["manifest_file"],
        seed=SEED,
        output_dir=env["root_dir"] / "page",
        key_dir=env["root_dir"] / "page_keys",
        page_version="1.0.0",
        root_dir=env["root_dir"],
    )

    assert "claude" not in html_path.read_text(encoding="utf-8").lower()
    assert "claude-haiku-5-5" in key_path.read_text(encoding="utf-8")


def test_the_cases_of_one_arm_must_record_the_same_table(tmp_path: Path) -> None:
    env = labelled_environment(
        tmp_path, dict.fromkeys(range(1, 51), ARM_HAIKU_PRIMARY), roles=ROLES
    )
    other = [{**ROLES[0], "model": "claude-other-9"}, ROLES[1]]
    env["manifest_cases"][0]["hidden_arm_identity"]["vlm_roles"] = other
    env["manifest_file"].write_text(json.dumps(env["manifest_cases"]), encoding="utf-8")

    with pytest.raises(_unblind_mod.ValidationError, match="different role tables"):
        unblind(env)


@pytest.mark.parametrize(
    "roles",
    [
        [],
        "merged_vlm",
        {"role": "merged_vlm"},
        [{"role": "merged_vlm", "provider": "claude-api"}],
        [{"role": "merged_vlm", "provider": "claude-api", "model": 5}],
        [{"role": "merged_vlm", "provider": "", "model": None}],
        [{"role": "merged vlm", "provider": "claude-api", "model": None}],
        [{"role": "merged_vlm", "provider": "claude-api", "model": None, "extra": 1}],
        [{"role": "<b>", "provider": "claude-api", "model": None}],
        [ROLES[0]] * 9,
    ],
)
def test_a_malformed_role_table_is_refused_by_the_page_and_the_unblinder(
    tmp_path: Path, roles: Any
) -> None:
    env = labelled_environment(tmp_path, {1: ARM_HAIKU_PRIMARY}, roles=roles)

    with pytest.raises(ValueError, match="not a role table"):
        generate_label_page(
            manifest_path=env["manifest_file"],
            seed=SEED,
            output_dir=env["root_dir"] / "page",
            key_dir=env["root_dir"] / "page_keys",
            page_version="1.0.0",
            root_dir=env["root_dir"],
        )
    case = {"case_id": "e2e-001", "hidden_arm_identity": {"vlm_roles": roles}}
    with pytest.raises(_unblind_mod.ValidationError, match="not a role table"):
        _unblind_mod.arm_role_table([case])


@pytest.mark.parametrize("label", [*ARM_LABELS])
def test_the_label_page_accepts_each_known_label(tmp_path: Path, label: str) -> None:
    env = labelled_environment(tmp_path, {1: label})

    generate_label_page(
        manifest_path=env["manifest_file"],
        seed=SEED,
        output_dir=env["root_dir"] / "page",
        key_dir=env["root_dir"] / "page_keys",
        page_version="1.0.0",
        root_dir=env["root_dir"],
    )


@pytest.mark.parametrize("label", ["qwen_local", "Haiku_Primary", "", 3, None, ["haiku_primary"]])
def test_the_label_page_refuses_an_unknown_label(tmp_path: Path, label: Any) -> None:
    env = _create_synthetic_environment(tmp_path)
    env["manifest_cases"][0]["hidden_arm_identity"]["vlm_arm"] = label
    env["manifest_file"].write_text(json.dumps(env["manifest_cases"]), encoding="utf-8")

    with pytest.raises(ValueError, match="not a known arm"):
        generate_label_page(
            manifest_path=env["manifest_file"],
            seed=SEED,
            output_dir=env["root_dir"] / "page",
            key_dir=env["root_dir"] / "page_keys",
            page_version="1.0.0",
            root_dir=env["root_dir"],
        )


def test_the_unblinder_refuses_an_unknown_label_in_a_tampered_key() -> None:
    cases = [{"case_id": "e2e-001", "hidden_arm_identity": {"vlm_arm": "qwen_local"}}]

    with pytest.raises(_unblind_mod.ValidationError, match="not a known arm"):
        _unblind_mod.partition_cases_by_arm(cases)


def test_a_case_without_a_label_is_partitioned_as_legacy() -> None:
    cases = [
        {"case_id": "a", "hidden_arm_identity": {}},
        {"case_id": "b"},
        {"case_id": "c", "hidden_arm_identity": {"vlm_arm": ARM_HAIKU_PRIMARY}},
    ]

    parts = _unblind_mod.partition_cases_by_arm(cases)

    assert sorted(parts) == [ARM_HAIKU_PRIMARY, ARM_UNLABELLED]
    assert [case["case_id"] for case in parts[ARM_UNLABELLED]] == ["a", "b"]


# ----------------------------------------------------------------------------- registration


def registration_module() -> Any:
    import importlib.util
    import sys

    path = ROOT / "scripts/r3_e2e/register_arm_jobs.py"
    spec = importlib.util.spec_from_file_location("scripts.r3_e2e.register_arm_jobs", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def write_plan(root: Path, name: str, prompts: list[str]) -> Path:
    document = _plan_dict(
        output_root="runs/e2e-test",
        cases=[
            {
                "case_id": f"e2e-{index}",
                "prompt": prompt,
                "n": 2,
                "generator_id": None,
                "seed": None,
                "allow_cloud": False,
                "aspect_ratio": None,
                "size": None,
            }
            for index, prompt in enumerate(prompts)
        ],
    )
    target = root / "configs/evaluation" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(document), encoding="utf-8")
    return target


def pinned(data: bytes) -> ClaudePrimaryVlmArm:
    return ClaudePrimaryVlmArm.model_validate(
        {
            "authorizing_decision": "412",
            "arm_id": "haiku-test-arm",
            "max_window_calls": 40,
            "repair_attempts": 1,
            "job_manifest_path": "./configs/evaluation/jobs.json",
            "job_manifest_sha256": hashlib.sha256(data).hexdigest(),
        }
    )


def test_registration_writes_a_manifest_the_loader_accepts_and_the_step_recognises(
    project_tmp: Path,
) -> None:
    register = registration_module().register
    plan = write_plan(project_tmp, "plan.json", ["a red cat", "Cho bé cầm một tô phở"])

    result = register(
        ProjectPaths(project_tmp), [plan], "412", Path("configs/evaluation/jobs.json")
    )

    data = (project_tmp / "configs/evaluation/jobs.json").read_bytes()
    assert result["jobs"] == 2 and result["granted_calls"] == 40
    assert result["job_manifest_sha256"] == hashlib.sha256(data).hexdigest()
    manifest = parse_arm_job_manifest(data, pinned(data))
    # The digest the step computes is the one registered, for non-ASCII text too.
    from tests.unit.merged_vlm_service_doubles import natural

    for prompt in ("a red cat", "Cho bé cầm một tô phở"):
        assert manifest.admits(mode="generate", original_sha256=natural(prompt).sha256)
    assert not manifest.admits(mode="edit", original_sha256=natural("a red cat").sha256)


def test_registration_is_create_only_and_refuses_repeats_and_unknown_decisions(
    project_tmp: Path,
) -> None:
    register = registration_module().register
    paths = ProjectPaths(project_tmp)
    plan = write_plan(project_tmp, "plan.json", ["a red cat"])
    twice = write_plan(project_tmp, "twice.json", ["same", "same"])
    out = Path("configs/evaluation/jobs.json")

    register(paths, [plan], "412", out)

    with pytest.raises(FileExistsError):
        register(paths, [plan], "412", out)
    with pytest.raises(ValueError, match="repeat"):
        register(paths, [twice], "412", Path("configs/evaluation/other.json"))
    with pytest.raises(ValueError, match="grants no arm calls"):
        register(paths, [plan], "413", Path("configs/evaluation/third.json"))


def test_registration_refuses_more_jobs_than_the_decision_granted(project_tmp: Path) -> None:
    register = registration_module().register
    plan = write_plan(project_tmp, "big.json", [f"prompt {index}" for index in range(41)])

    with pytest.raises(ValueError, match="between one job"):
        register(ProjectPaths(project_tmp), [plan], "412", Path("configs/evaluation/big-jobs.json"))
    assert not (project_tmp / "configs/evaluation/big-jobs.json").exists()


def test_registration_writes_only_below_configs(project_tmp: Path) -> None:
    register = registration_module().register
    plan = write_plan(project_tmp, "plan.json", ["a red cat"])

    for target in ("runs/jobs.json", "../jobs.json", "/tmp/jobs.json"):
        with pytest.raises(ProjectPathError):
            register(ProjectPaths(project_tmp), [plan], "412", Path(target))

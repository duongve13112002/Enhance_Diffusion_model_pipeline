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
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.claude_arm_manifest import parse_arm_job_manifest
from image_correction.claude_settings import ArmLimits, ClaudePrimaryVlmArm
from image_correction.paths import ProjectPathError, ProjectPaths
from image_correction.vlm_arm import (
    ARM_DEFAULT_ROUTE,
    ARM_HAIKU_BANNER,
    ARM_HAIKU_PRIMARY,
    ARM_LABELS,
    ARM_UNLABELLED,
    RunArmError,
    VlmArm,
    bound_identity,
    run_arm_identity,
)
from tests.support.c56_policy_fixtures import metric_targets
from tests.support.tracked_configs import copy_tracked_tree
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
    60,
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


def attributed(provider: str, *entries: str) -> dict[str, Any]:
    record = _completed_record()
    record["planner_attribution"] = {
        "planner_provider": provider,
        "attempt_sequence": list(entries),
        "reason_code": None,
        "untrusted_cause": None,
    }
    return record


ARM_ENTRY = "escalation:normal:succeeded"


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
            "prompt a": FakeScript([_State.COMPLETED], attributed("claude_haiku", ARM_ENTRY)),
            "prompt b": FakeScript(
                [_State.COMPLETED], attributed("local", "local:normal:succeeded")
            ),
        }
    )

    code, summary = run_arm(tmp_path, service, HAIKU)

    assert code == 1 and summary["arm_conflicts"] == 1
    rows = {row["case_id"]: row for row in summary["cases"]}
    assert "vlm_arm_conflict" not in rows["e2e-a"]
    assert rows["e2e-b"]["vlm_arm_conflict"] == "planner_not_claude"
    # The row's label is the route that planned it: the local job is not Haiku evidence (F5).
    assert (rows["e2e-a"]["vlm_arm"], rows["e2e-b"]["vlm_arm"]) == (
        ARM_HAIKU_PRIMARY,
        ARM_DEFAULT_ROUTE,
    )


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


def write_run(
    root: Path,
    name: str,
    record: dict[str, Any],
    case_ids: list[str],
    *,
    summary_record: dict[str, Any] | None = None,
    row_label: str | None = None,
) -> str:
    """A finished evaluation run directory (arm file and summary) as ``run_plan`` writes it."""

    run = root / "runs/e2e-test" / name
    run.mkdir(parents=True)
    (run / "vlm-arm.json").write_text(json.dumps(record), encoding="utf-8")
    rows = [
        {"case_id": case_id, "status": "completed", "vlm_arm": row_label or record["arm"]}
        for case_id in case_ids
    ]
    summary = {"vlm_arm": summary_record or record, "cases": rows}
    (run / "run-summary.json").write_text(json.dumps(summary), encoding="utf-8")
    return f"runs/e2e-test/{name}"


def labelled_environment(
    tmp_path: Path, arms: dict[int, str | None], *, roles: Any = None
) -> dict[str, Any]:
    """The tiny synthetic dataset whose given cases ran in a run directory of the given arm.

    The manifest names only the run (``run_directory``); the label and role table come from the
    run's own files. ``unlabelled_legacy`` is the one label that needs no run record.
    """

    env = _create_synthetic_environment(tmp_path)
    cases = env["manifest_cases"]
    by_label: dict[str, list[int]] = {}
    for index, label in arms.items():
        if label is not None:
            by_label.setdefault(label, []).append(index)
    for label, indexes in by_label.items():
        if label == ARM_UNLABELLED:
            for index in indexes:
                cases[index - 1]["hidden_arm_identity"]["vlm_arm"] = label
            continue
        record = (HAIKU if label == ARM_HAIKU_PRIMARY else DEFAULT).as_record()
        if roles is not None:
            record = {**record, "roles": roles}
        run = write_run(
            env["root_dir"], f"run-{label}", record, [cases[i - 1]["case_id"] for i in indexes]
        )
        for index in indexes:
            cases[index - 1]["hidden_arm_identity"]["run_directory"] = run
    env["manifest_file"].write_text(json.dumps(cases), encoding="utf-8")
    return env


def page(env: dict[str, Any], name: str = "page") -> tuple[Path, Path]:
    paths: tuple[Path, Path] = generate_label_page(
        manifest_path=env["manifest_file"],
        seed=SEED,
        output_dir=env["root_dir"] / name,
        key_dir=env["root_dir"] / (name + "_keys"),
        page_version="1.0.0",
        root_dir=env["root_dir"],
    )
    return paths


def unblind(
    env: dict[str, Any],
    *,
    usable: dict[int, str] | None = None,
    edit_key: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[dict[str, Any], str]:
    """Generate the page, rate every case satisfied, and unblind; ``usable`` overrides per case.

    ``edit_key`` changes the private key between the two steps (a stale or tampered key).
    """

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
    if edit_key is not None:
        edit_key(key)
        key_path.write_text(json.dumps(key), encoding="utf-8")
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
    result: tuple[dict[str, Any], str] = unblind_and_evaluate(
        ratings_path=export,
        blinding_key_path=key_path,
        prompts_path=env["prompts_file"],
        output_json_path=env["root_dir"] / "out.json",
        output_report_path=env["root_dir"] / "out.md",
        root_dir=env["root_dir"],
        confidence_alpha=0.05,
        metric_targets=metric_targets(),
    )
    return result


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


ROLES: list[dict[str, str | None]] = [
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


def test_a_haiku_section_without_a_recorded_table_says_so() -> None:
    lines = _unblind_mod._role_table_lines(None, required=True)

    assert lines == ["- **Role-to-provider table**: not recorded in the case identities."]
    assert _unblind_mod._role_table_lines(None, required=False) == []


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
    other: list[dict[str, str | None]] = [{**ROLES[0], "model": "claude-other-9"}, ROLES[1]]
    first = env["manifest_cases"][0]
    # Case 1 ran in another Haiku run that recorded another table: each run is consistent, but
    # the cases of one arm must not mix tables.
    first["hidden_arm_identity"]["run_directory"] = write_run(
        env["root_dir"], "run-other", {**HAIKU.as_record(), "roles": other}, [first["case_id"]]
    )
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
        [ROLES[0]] * 13,
    ],
)
def test_a_malformed_role_table_is_refused_by_the_page_and_the_unblinder(
    tmp_path: Path, roles: Any
) -> None:
    env = labelled_environment(tmp_path, {1: ARM_HAIKU_PRIMARY}, roles=roles)

    with pytest.raises(ValueError, match="role table"):
        page(env)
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


# ----------------------------------------------------------------------------- run-bound labels
# F2 (bug class: a label that reaches a report by hand-copying). Invariant: the arm of every
# reported case is derived by code from its run directory's arm file and summary, and a manifest
# or key that omits, contradicts or invents it is refused; sibling forms are swept below.

HAIKU_RUN = "runs/e2e-test/run-haiku_primary"


def edit_manifest(env: dict[str, Any], edit: Callable[[list[dict[str, Any]]], None]) -> None:
    edit(env["manifest_cases"])
    env["manifest_file"].write_text(json.dumps(env["manifest_cases"]), encoding="utf-8")


def move_images_into_run(env: dict[str, Any], index: int, run: str) -> None:
    case = env["manifest_cases"][index - 1]
    case_dir = env["root_dir"] / run / case["case_id"]
    case_dir.mkdir(parents=True)
    for field in ("generation_image_path", "corrected_image_path"):
        source = env["root_dir"] / case[field]
        shutil.copyfile(source, case_dir / source.name)
        case[field] = (case_dir / source.name).relative_to(env["root_dir"]).as_posix()
    env["manifest_file"].write_text(json.dumps(env["manifest_cases"]), encoding="utf-8")


def test_the_page_fills_the_label_and_the_table_from_the_run_by_code(tmp_path: Path) -> None:
    env = labelled_environment(
        tmp_path, dict.fromkeys(range(1, 51), ARM_HAIKU_PRIMARY), roles=ROLES
    )
    assert all("vlm_arm" not in case["hidden_arm_identity"] for case in env["manifest_cases"])

    _, key_path = page(env)

    identity = json.loads(key_path.read_text(encoding="utf-8"))["hidden_arm_identity"]["e2e-001"]
    assert identity["vlm_arm"] == ARM_HAIKU_PRIMARY and identity["vlm_roles"] == ROLES
    assert identity["run_directory"] == HAIKU_RUN


@pytest.mark.parametrize(
    "claim",
    [
        {"vlm_arm": ARM_DEFAULT_ROUTE},
        {"vlm_arm": ARM_UNLABELLED},
        {"vlm_roles": [{"role": "merged_vlm", "provider": "local_vlm", "model": None}]},
    ],
)
def test_a_hand_written_claim_that_contradicts_the_run_is_refused(
    tmp_path: Path, claim: dict[str, Any]
) -> None:
    env = labelled_environment(tmp_path, {1: ARM_HAIKU_PRIMARY})
    edit_manifest(env, lambda cases: cases[0]["hidden_arm_identity"].update(claim))

    with pytest.raises(ValueError, match="contradicts its run"):
        page(env)


@pytest.mark.parametrize("label", [ARM_HAIKU_PRIMARY, ARM_DEFAULT_ROUTE])
def test_an_arm_claimed_by_hand_with_no_run_record_is_refused(tmp_path: Path, label: str) -> None:
    env = _create_synthetic_environment(tmp_path)
    edit_manifest(env, lambda cases: cases[0]["hidden_arm_identity"].update({"vlm_arm": label}))

    with pytest.raises(ValueError, match="no run record backs"):
        page(env)


def test_a_role_table_claimed_by_hand_with_no_run_record_is_refused(tmp_path: Path) -> None:
    env = _create_synthetic_environment(tmp_path)
    edit_manifest(env, lambda cases: cases[0]["hidden_arm_identity"].update({"vlm_roles": ROLES}))

    with pytest.raises(ValueError, match="no run record backs"):
        page(env)


def test_a_manifest_may_not_omit_the_run_of_images_that_sit_inside_it(tmp_path: Path) -> None:
    env = labelled_environment(tmp_path, {1: ARM_HAIKU_PRIMARY})
    move_images_into_run(env, 1, HAIKU_RUN)
    edit_manifest(env, lambda cases: cases[0]["hidden_arm_identity"].pop("run_directory"))

    with pytest.raises(ValueError, match="must name that run"):
        page(env)


def test_a_manifest_may_not_name_another_run_for_images_that_sit_inside_a_run(
    tmp_path: Path,
) -> None:
    env = labelled_environment(tmp_path, {1: ARM_HAIKU_PRIMARY, 2: ARM_DEFAULT_ROUTE})
    move_images_into_run(env, 1, HAIKU_RUN)
    other = "runs/e2e-test/run-default_route"
    edit_manifest(
        env, lambda cases: cases[0]["hidden_arm_identity"].update({"run_directory": other})
    )

    with pytest.raises(ValueError, match="must name that run"):
        page(env)


def test_images_inside_the_run_that_the_manifest_names_are_accepted(tmp_path: Path) -> None:
    env = labelled_environment(tmp_path, {1: ARM_HAIKU_PRIMARY})
    move_images_into_run(env, 1, HAIKU_RUN)

    _, key_path = page(env)

    key = json.loads(key_path.read_text(encoding="utf-8"))
    assert key["hidden_arm_identity"]["e2e-001"]["vlm_arm"] == ARM_HAIKU_PRIMARY


def test_a_run_before_the_label_existed_is_legacy_and_claims_nothing(tmp_path: Path) -> None:
    env = _create_synthetic_environment(tmp_path)
    legacy = env["root_dir"] / "runs/e2e-test/run-legacy"
    legacy.mkdir(parents=True)
    (legacy / "run-summary.json").write_text(
        json.dumps({"vlm_arm": {"arm": ARM_UNLABELLED}, "cases": []}), encoding="utf-8"
    )
    edit_manifest(
        env,
        lambda cases: cases[0]["hidden_arm_identity"].update(
            {"run_directory": "runs/e2e-test/run-legacy"}
        ),
    )

    _, key_path = page(env)

    identity = json.loads(key_path.read_text(encoding="utf-8"))["hidden_arm_identity"]["e2e-001"]
    assert arm_label(identity) == ARM_UNLABELLED and "vlm_roles" not in identity


def arm_label(identity: dict[str, Any]) -> str:
    return str(identity.get("vlm_arm", ARM_UNLABELLED))


def test_the_arm_file_and_the_summary_must_agree_before_any_case_is_bound(tmp_path: Path) -> None:
    record = HAIKU.as_record()
    cases = ["e2e-001"]
    runs = {
        "ok": write_run(tmp_path, "ok", record, cases),
        "summary-arm-differs": write_run(
            tmp_path, "summary-arm-differs", record, cases, summary_record=DEFAULT.as_record()
        ),
        "case-missing": write_run(tmp_path, "case-missing", record, ["e2e-002"]),
        "row-label-differs": write_run(
            tmp_path, "row-label-differs", record, cases, row_label=ARM_DEFAULT_ROUTE
        ),
        "arm-file-missing": write_run(tmp_path, "arm-file-missing", record, cases),
        "summary-missing": write_run(tmp_path, "summary-missing", record, cases),
        "arm-file-corrupt": write_run(tmp_path, "arm-file-corrupt", record, cases),
        "role-table-bad": write_run(
            tmp_path, "role-table-bad", {**record, "roles": [{"role": "x"}]}, cases
        ),
        "decision-missing": write_run(
            tmp_path,
            "decision-missing",
            {key: value for key, value in record.items() if key != "authorizing_decision"},
            cases,
        ),
    }
    (tmp_path / runs["arm-file-missing"] / "vlm-arm.json").unlink()
    (tmp_path / runs["summary-missing"] / "run-summary.json").unlink()
    (tmp_path / runs["arm-file-corrupt"] / "vlm-arm.json").write_text("{", encoding="utf-8")

    assert run_arm_identity(tmp_path / runs["ok"], "e2e-001") == {
        "vlm_arm": ARM_HAIKU_PRIMARY,
        "vlm_roles": record["roles"],
    }
    for name, relative in runs.items():
        if name == "ok":
            continue
        with pytest.raises(RunArmError):
            run_arm_identity(tmp_path / relative, "e2e-001")


def test_bound_identity_is_a_closed_decision_over_claim_and_record() -> None:
    record = {"vlm_arm": ARM_HAIKU_PRIMARY, "vlm_roles": ROLES}

    assert bound_identity({}, record, require_claim=False) == record
    assert bound_identity(dict(record), record, require_claim=True) == record
    assert bound_identity({"route_id": "r"}, None, require_claim=True) == {"route_id": "r"}
    assert bound_identity({"vlm_arm": ARM_UNLABELLED}, None, require_claim=True)
    with pytest.raises(RunArmError, match="omits"):
        bound_identity({}, record, require_claim=True)
    with pytest.raises(RunArmError, match="contradicts"):
        bound_identity({"vlm_arm": ARM_DEFAULT_ROUTE}, record, require_claim=False)
    with pytest.raises(RunArmError, match="no run record"):
        bound_identity({"vlm_arm": ARM_HAIKU_PRIMARY}, None, require_claim=False)


@pytest.mark.parametrize("run_directory", ["../outside", "runs/e2e-test/absent", "", 3, " "])
def test_a_run_directory_outside_the_project_or_absent_is_refused(
    tmp_path: Path, run_directory: Any
) -> None:
    env = labelled_environment(tmp_path, {})
    edit_manifest(
        env,
        lambda cases: cases[0]["hidden_arm_identity"].update({"run_directory": run_directory}),
    )

    with pytest.raises(ValueError):
        page(env)


def test_a_key_that_dropped_the_label_of_a_labelled_run_is_refused_not_reported_as_legacy(
    tmp_path: Path,
) -> None:
    env = labelled_environment(tmp_path, dict.fromkeys(range(1, 51), ARM_HAIKU_PRIMARY))

    def drop(key: dict[str, Any]) -> None:
        for identity in key["hidden_arm_identity"].values():
            identity.pop("vlm_arm")
            identity.pop("vlm_roles")

    with pytest.raises(_unblind_mod.ValidationError, match="omits vlm_arm"):
        unblind(env, edit_key=drop)


def test_a_key_that_relabels_a_run_is_refused(tmp_path: Path) -> None:
    env = labelled_environment(tmp_path, dict.fromkeys(range(1, 51), ARM_HAIKU_PRIMARY))

    def relabel(key: dict[str, Any]) -> None:
        for identity in key["hidden_arm_identity"].values():
            identity["vlm_arm"] = ARM_DEFAULT_ROUTE

    with pytest.raises(_unblind_mod.ValidationError, match="contradicts"):
        unblind(env, edit_key=relabel)


def test_a_labelled_key_case_with_no_run_directory_is_refused(tmp_path: Path) -> None:
    env = labelled_environment(tmp_path, dict.fromkeys(range(1, 51), ARM_HAIKU_PRIMARY))

    def unlink(key: dict[str, Any]) -> None:
        key["hidden_arm_identity"]["e2e-001"].pop("run_directory")

    with pytest.raises(_unblind_mod.ValidationError, match="needs its run_directory"):
        unblind(env, edit_key=unlink)


def test_a_run_whose_arm_record_changed_after_the_key_was_made_is_refused(tmp_path: Path) -> None:
    env = labelled_environment(tmp_path, dict.fromkeys(range(1, 51), ARM_HAIKU_PRIMARY))

    def rewrite(key: dict[str, Any]) -> None:
        arm_file = env["root_dir"] / HAIKU_RUN / "vlm-arm.json"
        arm_file.write_text(json.dumps(DEFAULT.as_record()), encoding="utf-8")

    with pytest.raises(_unblind_mod.ValidationError, match="does not record the run's arm"):
        unblind(env, edit_key=rewrite)


def test_a_run_that_lost_its_arm_file_is_refused_when_its_summary_names_an_arm(
    tmp_path: Path,
) -> None:
    env = labelled_environment(tmp_path, dict.fromkeys(range(1, 51), ARM_HAIKU_PRIMARY))

    def lose(key: dict[str, Any]) -> None:
        (env["root_dir"] / HAIKU_RUN / "vlm-arm.json").unlink()

    with pytest.raises(_unblind_mod.ValidationError, match=r"no vlm-arm\.json"):
        unblind(env, edit_key=lose)


@pytest.mark.parametrize("run_directory", ["../outside", " ", 4])
def test_a_key_run_directory_outside_the_project_is_refused(
    tmp_path: Path, run_directory: Any
) -> None:
    env = labelled_environment(tmp_path, dict.fromkeys(range(1, 51), ARM_HAIKU_PRIMARY))

    def point(key: dict[str, Any]) -> None:
        key["hidden_arm_identity"]["e2e-001"]["run_directory"] = run_directory

    with pytest.raises(_unblind_mod.ValidationError):
        unblind(env, edit_key=point)


def test_a_key_with_no_run_link_at_all_is_legacy_the_named_residual(tmp_path: Path) -> None:
    # Residual (named in the task report): a key hand-edited to carry neither a label nor a run
    # directory cannot be tied to a run by the key alone; only the generator, which refuses an
    # unlinked case whose images sit in a labelled run, closes that gap by code.
    env = labelled_environment(tmp_path, dict.fromkeys(range(1, 51), ARM_HAIKU_PRIMARY))

    def strip(key: dict[str, Any]) -> None:
        key["hidden_arm_identity"] = {cid: {} for cid in key["hidden_arm_identity"]}

    payload, report = unblind(env, edit_key=strip)

    assert "arms" not in payload and ARM_HAIKU_BANNER not in report


def test_a_row_of_another_arm_in_the_run_keeps_its_case_out_of_the_arm(tmp_path: Path) -> None:
    # A job the run summary stamped as another arm (a route conflict) cannot be bound as Haiku.
    env = labelled_environment(tmp_path, {})
    run = write_run(
        env["root_dir"], "run-conflict", HAIKU.as_record(), ["e2e-001"], row_label=ARM_DEFAULT_ROUTE
    )
    edit_manifest(env, lambda cases: cases[0]["hidden_arm_identity"].update({"run_directory": run}))

    with pytest.raises(ValueError, match="no row of this case in the run's arm"):
        page(env)


# ---- every producer of a run or report carries the arm (F2 sweep, F6d)

SCRIPTS = ROOT / "scripts"
RUNTIME_ENTRY_POINTS = (
    "requirement_audit_runtime_from_settings",
    "generation_service_from_runtime",
    "CorrectionEditService",
)


# A planner-only experiment whose arm taxonomy is not the VLM arm record: ``vlm_arm_from_settings``
# would read its Claude planner profile as the default route, a wrong label. Its report names the
# provider and model it measured instead (value: the report key that carries the label).
OWN_LABEL = {
    "lmf1_experiment.py": '"provider_id": profile.provider_id',
    # Decision 691 harness: the same planner-only shape, labelled by the measured provider.
    "lmf691_negation.py": '"provider_id": profile.provider_id',
}


def test_every_script_that_builds_the_runtime_from_a_profile_stamps_the_arm() -> None:
    # Sibling-form sweep: a runner that can run the merged step (hence the arm) writes the arm
    # and the role table it ran, so no unlabelled artifact of an arm run exists.
    runners = sorted(
        path
        for path in SCRIPTS.rglob("*.py")
        if any(name in path.read_text(encoding="utf-8") for name in RUNTIME_ENTRY_POINTS)
    )

    assert [path.name for path in runners] == [
        "edit712_run.py",  # decision 712 runner: stamps the arm in its live summary
        "lmf1_experiment.py",  # T-LANG-MODEL-FIRST: labelled by its own report, see OWN_LABEL
        "lmf691_negation.py",  # decision 691: labelled by its own report, see OWN_LABEL
        "planner_effort_ab.py",  # decision 540: stamps the arm of each A/B profile
        "edit_capacity.py",
        "fold_risks_live.py",  # T-FOLD-RISKS: stamps the arm of the profile it ran
        "fold_risks_probe.py",  # same, both routes (claude and local)
        "planner_only.py",
        "run_generation_e2e.py",
        "wp10_vlm_live_requalification.py",
        "wp13_qwen_live.py",
    ]
    for path in runners:
        if path.name in OWN_LABEL:
            continue
        assert "vlm_arm_from_settings" in path.read_text(encoding="utf-8"), path.name
    # The exemption is reviewed: the script must still carry the label the reason names.
    for name, label in OWN_LABEL.items():
        assert label in (SCRIPTS / name).read_text(encoding="utf-8"), name


def test_the_http_run_carries_the_arm_of_the_profile_the_server_was_checked_against(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from types import SimpleNamespace

    seen: dict[str, Any] = {}

    async def fake_start(*args: Any, **kwargs: Any) -> Any:
        service = SimpleNamespace(aclose=_noop)
        return service, SimpleNamespace(base_url="https://203.0.113.9:1"), {"mode": "http"}

    async def fake_run_plan(*args: Any, **kwargs: Any) -> tuple[int, dict[str, Any]]:
        seen.update(kwargs)
        return 0, {}

    def fake_vlm_arm(settings: object, *, generation: bool = False) -> VlmArm:
        seen["arm_settings"] = settings
        seen["arm_generation"] = generation
        return HAIKU

    monkeypatch.setattr(drv, "_start_http_service", fake_start)
    monkeypatch.setattr(drv, "run_plan", fake_run_plan)
    monkeypatch.setattr(drv, "vlm_arm_from_settings", fake_vlm_arm)
    monkeypatch.setattr(drv, "probe_gpu", lambda: None)
    monkeypatch.setattr(drv, "loopback_endpoint", lambda url: False)
    monkeypatch.setattr(drv, "environment_document", lambda *a, **k: {})

    settings = object()
    asyncio.run(
        drv._run_http(
            SimpleNamespace(settings=settings),
            ProjectPaths(tmp_path),
            drv.parse_plan(_plan_dict()),
            "c" * 64,
            "run-1",
            Path("client.yaml"),
            correction=None,
            gpu_probe_timeout_seconds=15.0,
            config_path=Path("configs/profile.yaml"),
            config_sha256="a" * 64,
            runtime_sha256="b" * 64,
            methods={},
        )
    )

    assert seen["vlm_arm"] is HAIKU
    assert seen["arm_settings"] is settings
    assert seen["arm_generation"] is True


async def _noop() -> None:
    return None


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


def pinned(data: bytes, **updates: Any) -> ClaudePrimaryVlmArm:
    return ClaudePrimaryVlmArm.model_validate(
        {
            "authorizing_decision": "412",
            "arm_id": "haiku-test-arm",
            "max_window_calls": 60,
            "repair_attempts": 1,
            "job_manifest_path": "./configs/evaluation/jobs.json",
            "job_manifest_sha256": hashlib.sha256(data).hexdigest(),
            **updates,
        }
    )


def runtime_profile(root: Path, decision: str = "412", **arm: Any) -> Path:
    """A project-local runtime profile that declares the arm window of ``decision``."""

    from tests.unit.test_claude_arm_config import overlaid

    copy_tracked_tree(ROOT, root)
    raw = overlaid()
    raw["claude"]["escalation"]["primary_vlm_arm"].update(authorizing_decision=decision, **arm)
    target = root / "configs/stack-registration.yaml"
    target.write_text(yaml.safe_dump(raw), encoding="utf-8")
    return Path("configs/stack-registration.yaml")


def test_registration_writes_a_manifest_the_loader_accepts_and_the_step_recognises(
    project_tmp: Path,
) -> None:
    register = registration_module().register
    plan = write_plan(project_tmp, "plan.json", ["a red cat", "Cho bé cầm một tô phở"])

    profile = runtime_profile(project_tmp)

    result = register(
        ProjectPaths(project_tmp), [plan], "412", Path("configs/evaluation/jobs.json"), profile
    )

    data = (project_tmp / "configs/evaluation/jobs.json").read_bytes()
    assert result["jobs"] == 2 and result["window_limit"] == "60"
    assert result["job_manifest_sha256"] == hashlib.sha256(data).hexdigest()
    bound = result["bound_limits"]
    limits = ArmLimits(**{**bound, "granted_roles": tuple(bound["granted_roles"])})
    assert limits.window_calls == 60
    manifest = parse_arm_job_manifest(data, pinned(data), limits)
    assert manifest.limits == limits and manifest.limits_bound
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

    profile = runtime_profile(project_tmp)

    register(paths, [plan], "412", out, profile)

    with pytest.raises(FileExistsError):
        register(paths, [plan], "412", out, profile)
    with pytest.raises(ValueError, match="repeat"):
        register(paths, [twice], "412", Path("configs/evaluation/other.json"), profile)
    with pytest.raises(ValueError, match="does not declare the arm window"):
        register(paths, [plan], "413", Path("configs/evaluation/third.json"), profile)


def test_registration_refuses_more_jobs_than_the_window_limit(project_tmp: Path) -> None:
    register = registration_module().register
    plan = write_plan(project_tmp, "big.json", [f"prompt {index}" for index in range(61)])
    profile = runtime_profile(project_tmp)

    with pytest.raises(ValueError, match="between one job"):
        register(
            ProjectPaths(project_tmp),
            [plan],
            "412",
            Path("configs/evaluation/big-jobs.json"),
            profile,
        )
    assert not (project_tmp / "configs/evaluation/big-jobs.json").exists()


def test_registration_binds_an_explicit_null_window_and_lists_any_number_of_jobs(
    project_tmp: Path,
) -> None:
    register = registration_module().register
    plan = write_plan(project_tmp, "big.json", [f"prompt {index}" for index in range(61)])
    profile = runtime_profile(project_tmp, max_window_calls=None)

    result = register(
        ProjectPaths(project_tmp),
        [plan],
        "412",
        Path("configs/evaluation/open-jobs.json"),
        profile,
    )

    data = (project_tmp / "configs/evaluation/open-jobs.json").read_bytes()
    assert result["jobs"] == 61 and result["window_limit"] == "unlimited"
    assert json.loads(data)["limits"]["window_calls"] is None


def test_registration_writes_only_below_configs(project_tmp: Path) -> None:
    register = registration_module().register
    plan = write_plan(project_tmp, "plan.json", ["a red cat"])
    profile = runtime_profile(project_tmp)

    for target in ("runs/jobs.json", "../jobs.json", "/tmp/jobs.json"):
        with pytest.raises(ProjectPathError):
            register(ProjectPaths(project_tmp), [plan], "412", Path(target), profile)

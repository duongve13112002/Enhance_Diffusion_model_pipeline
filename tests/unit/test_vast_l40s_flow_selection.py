"""Offline checks of the L40S render and consumer graph."""

from __future__ import annotations

import argparse
import copy
import io
import json
import subprocess
import sys
from collections.abc import Mapping
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from typing import Any, BinaryIO
from unittest.mock import Mock

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from image_correction import vast_flow_profile, vast_host
from tests.unit import test_vast_flow_profile as flow_profile_tests
from tests.unit.test_vast_flow_profile import BASE_CONFIG, RUN_DIR, _reports
from tests.unit.test_vast_host import L40S_ROW

# Shared fixture, bound by assignment so pyflakes does not report each test argument (F811).
project = flow_profile_tests.project

ROOT = Path(__file__).resolve().parents[2]
HOST_PROFILE = ROOT / "configs/vast/l40s-host.json"
LIVE_FLOWS = ("flow-generation", "flow-edit", "flow-generate-edit", "flow-followups")
PROOF_FILES = {
    "plan-flux-live": "flux-base/flux2-qualification.json",
    "plan-flux-service": "flux-service/flux2-service-concurrency.json",
    "requal-flux-images-edit": "flux-images-edit/images-edit-capability.json",
    "plan-qwen-live": "qwen-base/qwen21-qualification.json",
    "plan-qwen-service": "qwen-service/qwen21-service-concurrency.json",
    "plan-qwen-http": "qwen-http/qwen21-http-qualification.json",
    "requal-qwen-images-edit": "qwen-images-edit/images-edit-capability.json",
    "plan-sdxl-manifest": "sdxl-smoke-request.json",
    "plan-sdxl-live": "sdxl-base/sdxl-editor-qualification.json",
    "plan-sdxl-service": "sdxl-service/sdxl-editor-service-concurrency.json",
    "requal-sdxl-images-edit": "sdxl-images-edit/images-edit-capability.json",
}
RENDERERS = {
    "generation": "flow-profiles",
    "edit": "flow-profiles-edit",
    "generate-edit": "flow-profiles-generate-edit",
    "followups": "flow-profiles-followups",
    "edit-qwen": "flow-profiles-edit-qwen",
    "edit-sdxl": "flow-profiles-edit-sdxl",
    "set-count-verify": "flow-profiles-count-verify",
}


def _write(root: Path, relative: str, content: str = "{}") -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _run_offline_plan(
    root: Path,
    *,
    failed_steps: frozenset[str] = frozenset(),
    absent_reports: frozenset[str] = frozenset(),
    place_files: bool = True,
    cut: bool = False,
    stage_combined_flow_profiles: bool = False,
) -> dict[str, vast_host.StepResult]:
    """Run real graph and metadata commands with qualification and GPU process doubles."""
    profile = vast_host.load_host_profile(HOST_PROFILE)
    run_dir = root / RUN_DIR
    run_dir.mkdir(parents=True, exist_ok=True)
    args = argparse.Namespace(
        python="test-python",
        config=BASE_CONFIG,
        embedding_config="configs/evaluation/vast-l40s-embedding.local.yaml",
        host_profile="configs/vast/l40s-host.json",
    )
    context = vast_host._plan_context(profile, root, run_dir, args)
    spec = vast_flow_profile.load_spec(root)
    for key in ("source_image", "reference_image_0", "reference_image_1", "source_approval"):
        _write(root, context[key])
    if place_files:
        # Exercise real placement of the available subset, using a synthetic transfer package.
        marker = "data/knowledge/unit-transfer-marker.json"
        _write(root, marker)
        transferred = tuple(row for row in spec.transfer if (root / row.path).exists())
        vast_flow_profile.build_transfer(
            root, replace(spec, transfer=transferred), context["transfer_dir"]
        )
        (root / marker).unlink()

    def popen(argv: list[str], *, stdout: BinaryIO, **kwargs: Any) -> subprocess.Popen[bytes]:
        step_id = Path(stdout.name).stem
        process = Mock(spec=subprocess.Popen)
        if step_id in failed_steps:
            process.wait.return_value = 9
        elif argv[3] == "image_correction.vast_flow_profile":
            cli = vast_flow_profile.build_parser().parse_args(argv[4:])
            if (
                stage_combined_flow_profiles
                and cli.command == "render"
                and cli.flow
                in (
                    ["generate-edit"],
                    ["followups"],
                )
            ):
                # R1's combined profiles have no admitting composition. This double exists only
                # to exercise the follow-up runner edge if its own profile has already rendered.
                flow = spec.flows[cli.flow[0]]
                for doc_id in (flow.config_doc, flow.preflight_doc, flow.client_doc):
                    if doc_id is not None:
                        _write(root, spec.documents[doc_id].output)
                process.wait.return_value = 0
            else:
                log = io.StringIO()
                with redirect_stdout(log), redirect_stderr(log):
                    process.wait.return_value = vast_flow_profile.main(argv[4:])
                stdout.write(log.getvalue().encode("utf-8"))
        else:
            if step_id in PROOF_FILES and step_id not in absent_reports:
                _write(run_dir, PROOF_FILES[step_id], json.dumps({"test_producer": step_id}))
            process.wait.return_value = 0
        return process

    rows = vast_host.run_plan(
        profile,
        root,
        run_dir,
        steps=vast_host.select_steps(profile, phase="plan", only=()),
        context=context,
        physical_mib=46_068,
        dry_run=False,
        runner=lambda argv: (0, L40S_ROW),
        popen=popen,
        cut_ids=vast_host.select_cut_ids(profile, len(profile.session.cut_order) if cut else 0),
    )
    return {row.step_id: row for row in rows}


def test_missing_optional_reports_and_dropped_sets_leave_main_flows_eligible(project: Path) -> None:
    rows = _run_offline_plan(
        project,
        failed_steps=frozenset({"plan-qwen-live", "plan-sdxl-live"}),
    )
    assert rows["place-transfer"].outcome == "passed"
    assert (project / "data/knowledge/unit-transfer-marker.json").is_file()
    assert not (project / "runs/r3-gpu4/20261017-w4/plans").exists()
    assert rows["flow-generation"].outcome == rows["flow-edit"].outcome == "passed"
    assert rows["flow-profiles-generate-edit"].reason == "exit_code_2"
    assert rows["flow-profiles-followups"].reason == "exit_code_2"
    assert rows["compare-flux-reference-count"].outcome == "passed"
    for arm in ("qwen-image-10", "sdxl-10"):
        assert rows[f"arm-{arm}"].outcome == "not_run"
    assert rows["set-count-verify"].reason == "dependency_flow-profiles-count-verify_not_passed"
    spec = vast_flow_profile.load_spec(project)
    edit_profile = spec.documents[spec.flows["edit"].config_doc].output
    built = yaml.safe_load((project / edit_profile).read_bytes())
    for bound in spec.evidence["flux"]:
        if bound.report is not None:
            report = f"{RUN_DIR}/{bound.report}"
            assert vast_flow_profile.lookup(built, bound.path_key) == f"./{report}"
            assert vast_flow_profile.lookup(
                built, vast_flow_profile.sha_key(bound.path_key)
            ) == vast_flow_profile.sha256_file(project / report)


@pytest.mark.parametrize("producer_failed", [False, True])
def test_missing_own_proof_cannot_be_replaced_by_a_stale_profile(
    project: Path, producer_failed: bool
) -> None:
    producer = "plan-flux-service"
    spec = vast_flow_profile.load_spec(project)
    stale = spec.documents[spec.flows["edit"].config_doc].output
    _write(project, stale, "# Stale profile from another rental")
    if producer_failed:
        _write(project / RUN_DIR, PROOF_FILES[producer], '{"test_stale_proof": true}')

    rows = _run_offline_plan(
        project,
        failed_steps=frozenset({producer}) if producer_failed else frozenset(),
        absent_reports=frozenset({producer}),
    )

    assert rows["flow-profiles-edit"].reason == (
        "dependency_plan-flux-service_not_passed" if producer_failed else "exit_code_2"
    )
    for step_id in LIVE_FLOWS:
        assert rows[step_id].outcome == "not_run"
    assert rows["flow-edit"].reason == "dependency_flow-profiles-edit_not_passed"
    assert rows["compare-flux-reference-count"].outcome == "not_run"
    assert rows["compare-qwen-image-edit"].outcome == "passed"
    assert rows["compare-sdxl-edit"].outcome == "passed"
    assert (project / stale).read_text(encoding="utf-8") == "# Stale profile from another rental"


def test_absent_edit_plan_keeps_unrelated_main_flows_eligible(project: Path) -> None:
    spec = vast_flow_profile.load_spec(project)
    (project / spec.flows["edit"].plan).unlink()
    rows = _run_offline_plan(project)
    assert rows["flow-profiles-edit"].reason == f"missing_input:{spec.flows['edit'].plan}"
    assert rows["flow-edit"].outcome == "not_run"
    assert rows["flow-generation"].outcome == "passed"
    assert rows["flow-profiles-generate-edit"].reason == "exit_code_2"
    assert rows["flow-profiles-followups"].reason == "exit_code_2"


@pytest.mark.parametrize("producer_failed", [False, True])
def test_qwen_http_failure_or_absent_report_only_blocks_its_own_arm(
    project: Path, producer_failed: bool
) -> None:
    producer = "plan-qwen-http"
    rows = _run_offline_plan(
        project,
        failed_steps=frozenset({producer}) if producer_failed else frozenset(),
        absent_reports=frozenset({producer}),
    )
    if producer_failed:
        assert rows["requal-qwen-images-edit"].reason == "dependency_plan-qwen-http_not_passed"
        assert rows["flow-profiles-edit-qwen"].reason == (
            "dependency_requal-qwen-images-edit_not_passed"
        )
    else:
        assert rows["flow-profiles-edit-qwen"].reason == "exit_code_2"
    assert rows["compare-qwen-image-edit"].outcome == "not_run"
    assert rows["flow-generation"].outcome == rows["flow-edit"].outcome == "passed"
    assert rows["compare-sdxl-edit"].outcome == "passed"
    assert rows["compare-flux-reference-count"].outcome == "passed"


def test_failed_transfer_does_not_authorize_preexisting_edit_inputs(project: Path) -> None:
    spec = vast_flow_profile.load_spec(project)
    assert (project / spec.flows["edit"].plan).is_file()
    rows = _run_offline_plan(project, place_files=False)
    assert rows["place-transfer"].outcome == "not_run"
    for renderer in RENDERERS.values():
        assert rows[renderer].reason == "dependency_place-transfer_not_passed"
    assert rows["comparison-specs"].reason == "dependency_place-transfer_not_passed"


def test_maximum_cut_preserves_qualified_main_flows_and_their_producers(project: Path) -> None:
    rows = _run_offline_plan(project, cut=True)
    assert rows["flow-generation"].outcome == rows["flow-edit"].outcome == "passed"
    assert rows["flow-profiles-generate-edit"].reason == "exit_code_2"
    assert rows["flow-profiles-followups"].reason == "exit_code_2"
    assert rows["plan-flux-service"].outcome == "passed"
    assert rows["arm-flux-ref-4"].reason == "cut_order"
    assert rows["compare-flux-reference-count"].outcome == "not_run"
    assert rows["flow-profiles-edit-qwen"].reason == "dependency_plan-qwen-service_not_passed"
    assert rows["flow-profiles-edit-sdxl"].reason == "dependency_plan-sdxl-service_not_passed"


def test_followups_require_the_generate_edit_run_even_with_a_valid_render(project: Path) -> None:
    rows = _run_offline_plan(
        project,
        failed_steps=frozenset({"flow-generate-edit"}),
        stage_combined_flow_profiles=True,
    )
    assert rows["flow-profiles-followups"].outcome == "passed"
    assert rows["flow-followups"].reason == "dependency_flow-generate-edit_not_passed"
    assert rows["flow-generation"].outcome == "passed"
    assert rows["flow-edit"].outcome == "passed"


def test_count_qualification_can_render_without_editor_proofs(project: Path) -> None:
    spec_path = project / "configs/vast/flow-profiles.json"
    spec = json.loads(spec_path.read_bytes())
    flow = spec["flows"]["set-count-verify"]
    # Pin the committed example bytes in the synthetic spec and leave the production pin intact.
    example = project / "configs/evaluation/count-verifier-set.example.json"
    plan = project / flow["plan"]
    plan.parent.mkdir(parents=True)
    plan.write_bytes(example.read_bytes())
    flow["plan_sha256"] = vast_flow_profile.sha256_file(plan)
    spec_path.write_text(json.dumps(spec), encoding="utf-8")

    rows = _run_offline_plan(
        project,
        failed_steps=frozenset({"plan-flux-live", "plan-qwen-live", "plan-sdxl-live"}),
    )
    assert (
        rows["flow-profiles-count-verify"].outcome == rows["set-count-verify"].outcome == "passed"
    )
    assert all(rows[step_id].outcome == "not_run" for step_id in LIVE_FLOWS)


def test_committed_render_commands_select_exactly_their_own_flow() -> None:
    profile = vast_host.load_host_profile(HOST_PROFILE)
    found = {}
    for step in profile.steps:
        if "render" in step.command and "image_correction.vast_flow_profile" in step.command:
            args = vast_flow_profile.build_parser().parse_args(step.command[4:])
            assert args.flow is not None and len(args.flow) == 1
            assert args.flow[0] not in found
            found[args.flow[0]] = step.step_id
    assert found == RENDERERS


def test_default_render_remains_incomplete_with_only_flux_qualified(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    spec = vast_flow_profile.load_spec(project)
    # Exclude the known-unloadable R1 composition by removing only these fixture plans. The
    # full render must report an incomplete scope instead of certifying its loadable profiles.
    for flow_id in ("generate-edit", "followups"):
        (project / spec.flows[flow_id].plan).unlink()
    for step_id, proof in PROOF_FILES.items():
        if "flux" in step_id:
            _write(project / RUN_DIR, proof, json.dumps({"test_producer": step_id}))
    cli = [
        "--project-root",
        str(project),
        "render",
        "--run-dir",
        RUN_DIR,
        "--base-config",
        BASE_CONFIG,
    ]
    assert vast_flow_profile.main(cli) == 2
    report = json.loads(capsys.readouterr().out)
    assert not report["stages_verified"]
    rows = {row["flow"]: row for row in report["flows"]}
    assert rows.keys() == spec.flows.keys()
    assert rows["generation"]["status"] == "rendered"
    assert rows["edit-qwen"]["status"] == "not_run"
    unknown_flow = "generat\u0456on"
    assert vast_flow_profile.main([*cli, "--flow", unknown_flow]) == 2
    assert f"flow {unknown_flow} is not defined" in capsys.readouterr().err


@pytest.mark.parametrize("policy", [{}, {"allow_cloud": True}])
def test_count_stage_refuses_missing_or_open_cloud_policy(policy: dict[str, bool]) -> None:
    spec = vast_flow_profile.load_spec(ROOT)
    document = spec.flows["set-count-verify"].config_doc
    built = {document: {"policy": policy}}
    with pytest.raises(vast_flow_profile.FlowProfileError, match=r"policy\.allow_cloud"):
        vast_flow_profile.check_stages(spec, built, selected_documents=frozenset(built))


@given(
    lost=st.sets(
        st.sampled_from(
            (
                "place-transfer",
                "plan-flux-live",
                "plan-flux-service",
                "requal-flux-images-edit",
                "plan-qwen-live",
                "plan-qwen-http",
                "plan-sdxl-service",
                "flow-profiles-count-verify",
                "flow-profiles-edit",
                "flow-generate-edit",
            )
        )
    ),
    cut=st.integers(
        min_value=0, max_value=len(vast_host.load_host_profile(HOST_PROFILE).session.cut_order)
    ),
)
def test_main_gate_dependency_closure_matches_its_evidence(lost: set[str], cut: int) -> None:
    profile = vast_host.load_host_profile(HOST_PROFILE)
    cut_ids = vast_host.select_cut_ids(profile, cut)
    required = {"place-transfer", "plan-flux-live", "plan-flux-service", "requal-flux-images-edit"}
    assert not required.intersection(cut_ids)
    assert not set(LIVE_FLOWS).intersection(cut_ids)

    closure: dict[str, set[str]] = {}
    for step in profile.steps:
        dependencies = set(step.depends_on)
        closure[step.step_id] = dependencies.union(*(closure[dep] for dep in step.depends_on))
    for step_id in LIVE_FLOWS:
        flow = step_id.removeprefix("flow-")
        expected = required | {RENDERERS[flow]}
        if flow == "followups":
            expected |= {"flow-generate-edit", RENDERERS["generate-edit"]}
        assert expected <= closure[step_id]
        assert closure[step_id].isdisjoint(cut_ids)
        assert lost.intersection(closure[step_id]) == lost.intersection(expected)


@pytest.mark.parametrize("step_id", ["flow-profiles", "plan-qwen-http"])
def test_render_estimate_and_timeout_are_validated_profile_values(step_id: str) -> None:
    raw = json.loads(HOST_PROFILE.read_bytes())
    original = vast_host.parse_host_profile(raw)
    row = next(row for row in raw["steps"] if row["id"] == step_id)
    timeout_override = row["timeout_minutes"] + 1
    row.update(minutes=row["minutes"] + 1, timeout_minutes=timeout_override)
    changed = vast_host.parse_host_profile(raw)
    step = next(step for step in changed.steps if step.step_id == step_id)
    assert step.timeout_minutes == timeout_override
    assert vast_host.total_minutes(changed.steps, fetch_jobs=changed.fetch_jobs) == (
        vast_host.total_minutes(original.steps, fetch_jobs=original.fetch_jobs) + 1
    )
    row["timeout_minutes"] = 1
    with pytest.raises(vast_host.VastHostError, match="timeout_minutes"):
        vast_host.parse_host_profile(raw)
    row.update(minutes=0, timeout_minutes=timeout_override)
    with pytest.raises(vast_host.VastHostError, match="minutes"):
        vast_host.parse_host_profile(raw)


@pytest.mark.parametrize(
    ("service", "later_flow"), [("knowledge", "edit"), ("dino", "generate-edit")]
)
@pytest.mark.parametrize("failure", ["interrupt", "loader", "replace"])
def test_failed_later_render_preserves_generation_shared_services(
    project: Path, monkeypatch: pytest.MonkeyPatch, service: str, later_flow: str, failure: str
) -> None:
    spec = vast_flow_profile.load_spec(project)
    _reports(project, spec)
    assert vast_flow_profile.render_all(
        project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["generation"]
    )["stages_verified"]
    profile = vast_host.load_host_profile(HOST_PROFILE)
    listeners = vast_flow_profile.flow_service_table(
        spec,
        "generation",
        embedding=(profile.embedding_port, "configs/evaluation/vast-l40s-embedding.local.yaml"),
    )
    vast_flow_profile.validate_listener_bindings(project, listeners)
    shared = [
        project / spec.documents[name].output for name in spec.flows["generation"].service_docs
    ]
    prior_bytes = {path: path.read_bytes() for path in shared}
    prior_files = set(shared[0].parent.iterdir())
    target = project / spec.documents[f"{service}-service"].output
    dump = vast_flow_profile.dump_document
    replace_file = Path.replace

    def fail_dump(document: Mapping[str, Any]) -> str:
        if document.get("service_profile") != service:
            return dump(document)
        if failure == "interrupt":
            raise KeyboardInterrupt("shared profile staging interrupted")
        modified = copy.deepcopy(dict(document))
        modified[service]["api"]["port"] = 0
        return dump(modified)

    def fail_replace(path: Path, destination: Path) -> Path:
        if destination == target:
            raise PermissionError("shared profile replacement refused")
        return replace_file(path, destination)

    if failure == "replace":
        monkeypatch.setattr(Path, "replace", fail_replace)
        expected: tuple[type[BaseException], str] = (PermissionError, "replacement refused")
    else:
        monkeypatch.setattr(vast_flow_profile, "dump_document", fail_dump)
        expected = (
            (KeyboardInterrupt, "staging interrupted")
            if failure == "interrupt"
            else (vast_flow_profile.FlowProfileError, f"document {service}-service was refused")
        )
    error, match = expected
    with pytest.raises(error, match=match):
        vast_flow_profile.render_all(
            project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=[later_flow]
        )
    assert {path: path.read_bytes() for path in shared} == prior_bytes
    assert set(shared[0].parent.iterdir()) == prior_files
    vast_flow_profile.validate_listener_bindings(project, listeners)


def test_shared_profile_publishes_only_after_the_real_loader_accepts_it(project: Path) -> None:
    spec = vast_flow_profile.load_spec(project)
    # The shared fixture already published the listener used by roster checks.
    service = spec.documents["dino-service"]
    fresh_output = Path(service.output).with_name("first-dino.local.yaml")
    doc = replace(service, output=fresh_output.as_posix())
    target = project / doc.output
    assert not target.exists()
    built = vast_flow_profile.build_document(project, doc, base_config=BASE_CONFIG)
    before = set(target.parent.iterdir())
    built["dino"]["api"]["port"] = 0
    with pytest.raises(
        vast_flow_profile.FlowProfileError, match="document dino-service was refused"
    ):
        vast_flow_profile._publish_shared_service(project, doc, built)
    assert not target.exists() and set(target.parent.iterdir()) == before

    for port in (8098, 8198):
        built["dino"]["api"]["port"] = port
        vast_flow_profile._publish_shared_service(project, doc, built)
        assert yaml.safe_load(target.read_bytes())["dino"]["api"]["port"] == port
    assert set(target.parent.iterdir()) == before | {target}


@pytest.mark.parametrize("outward", [False, True])
def test_shared_profile_publication_refuses_a_redirected_destination(
    project: Path, tmp_path: Path, outward: bool
) -> None:
    spec = vast_flow_profile.load_spec(project)
    doc = spec.documents["dino-service"]
    destination = (tmp_path if outward else project) / "other-directory"
    destination.mkdir()
    # The output's lexical directory is valid, but its canonical parent is redirected.
    linked = project / "configs/preflight"
    linked.rename(project / "configs/original-preflight")
    if sys.platform == "win32":
        subprocess.run(
            ["cmd", "/d", "/c", "mklink", "/J", str(linked), str(destination)],
            check=True,
            capture_output=True,
            timeout=30,
        )
    else:
        linked.symlink_to(destination, target_is_directory=True)
    try:
        redirected = replace(doc, output=f"configs/preflight/{Path(doc.output).name}")
        with pytest.raises(vast_flow_profile.FlowProfileError, match="output path is invalid"):
            vast_flow_profile._publish_shared_service(project, redirected, {})
        assert list(destination.iterdir()) == []
    finally:
        if sys.platform == "win32":
            linked.rmdir()
        else:
            linked.unlink()
        (project / "configs/original-preflight").rename(linked)

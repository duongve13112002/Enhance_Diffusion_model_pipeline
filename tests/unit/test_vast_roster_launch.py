"""CPU contracts for ordinary Vast roster refusal at render and pre-launch."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

from image_correction import vast_flow_profile as vfp
from tests.knowledge_curator_support import link_directory, remove_link
from tests.unit import test_vast_flow_profile as fixture_data

# Shared fixture, bound by assignment so pyflakes does not report each test argument (F811).
project = fixture_data.project

_ARM = "refverify-off"
_PLACEMENT_ARM = "placement-replan"


def _render(project: Path, spec: vfp.FlowProfileSpec, flow_id: str) -> None:
    report = vfp.render_all(
        project,
        spec,
        base_config=fixture_data.BASE_CONFIG,
        run_dir=fixture_data.RUN_DIR,
        flows=[flow_id],
    )
    assert report["flows"][0]["status"] == "rendered"


def _set_budget(path: Path, prefix: str, budget: int) -> bytes:
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    value = vfp.lookup(document, f"{prefix}.gpu_vram_budget_bytes")
    value[0] = budget
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    return path.read_bytes()


@pytest.mark.parametrize("flow_id", ["generation", "set-340-generation"])
def test_over_card_render_does_not_publish_flow_files(project: Path, flow_id: str) -> None:
    spec = fixture_data._spec_with_set_plans(project)
    fixture_data._reports(project, spec)
    # Restore the real declared VLM budget, which overcommits the DINO roster.
    (project / fixture_data.VLM_PROFILE).write_bytes(
        (fixture_data.ROOT / fixture_data.VLM_PROFILE).read_bytes()
    )
    flow = spec.flows[flow_id]
    outputs = [spec.documents[name].output for name in (flow.config_doc, flow.preflight_doc)]
    if flow.plan_variant is not None:
        outputs.append(flow.plan_variant.output)

    with pytest.raises(vfp.FlowProfileError, match="does not fit GPU 0"):
        _render(project, spec, flow_id)

    assert not [path for path in outputs if (project / path).exists()]


def test_over_card_arm_does_not_publish_its_derived_plan(project: Path) -> None:
    spec = fixture_data._spec()
    fixture_data._reports(project, spec)
    (project / fixture_data.VLM_PROFILE).write_bytes(
        (fixture_data.ROOT / fixture_data.VLM_PROFILE).read_bytes()
    )

    with pytest.raises(vfp.FlowProfileError, match="does not fit GPU 0"):
        vfp.render_arm(
            project,
            spec,
            _ARM,
            base_config=fixture_data.BASE_CONFIG,
            run_dir=fixture_data.RUN_DIR,
        )

    tag = f"vast-arm-{_ARM}"
    assert not (project / spec.arm_plan_directory / f"{_ARM}.json").exists()
    assert not (project / vfp.arm_output(tag, "config")).exists()
    assert not (project / vfp.arm_output(tag, "preflight")).exists()


@pytest.mark.parametrize("modified", ["host-member", "runtime", "service", "arm-runtime"])
def test_prelaunch_refuses_stale_rendered_over_card_claims(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    modified: str,
) -> None:
    spec = fixture_data._spec()
    fixture_data._reports(project, spec)
    flow = spec.flows["generation"]
    _render(project, spec, flow.flow_id)
    argv = ["--project-root", str(project), "services", "--flow", flow.flow_id]
    runtime = spec.documents[flow.config_doc].output
    if modified == "arm-runtime":
        arm = vfp.render_arm(
            project,
            spec,
            _ARM,
            base_config=fixture_data.BASE_CONFIG,
            run_dir=fixture_data.RUN_DIR,
        )
        runtime = arm["documents"]["config"]
        argv.extend(["--arm", _ARM])
    argv.append("--validate-bindings")
    monkeypatch.setattr(vfp, "os", SimpleNamespace(environ={}))
    monkeypatch.setattr(vfp, "foreign_credential_findings", lambda *_args: [])
    assert vfp.main(argv) == 0
    assert capsys.readouterr().out

    if modified == "service":
        path = project / spec.documents["dino-service"].output
        prefix = spec.gpu_roster.members["dino"].path
    elif modified == "host-member":
        path = project / fixture_data.VLM_PROFILE
        prefix = spec.gpu_roster.members["vlm"].path
    else:
        path = project / runtime
        prefix = spec.gpu_roster.members["flux"].path
    stale = _set_budget(path, prefix, fixture_data.CARD_BYTES)

    assert vfp.main(argv) == 2
    captured = capsys.readouterr()
    assert "flow generation: its GPU roster does not fit GPU 0" in captured.err
    assert not captured.out
    assert path.read_bytes() == stale


def test_prelaunch_refuses_a_missing_roster_claim(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    spec = fixture_data._spec()
    fixture_data._reports(project, spec)
    _render(project, spec, "edit")
    path = project / fixture_data.VLM_PROFILE
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    del document["vision"]["resources"]["gpu_vram_budget_bytes"]
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    monkeypatch.setattr(vfp, "foreign_credential_findings", lambda *_args: [])
    assert (
        vfp.main(
            ["--project-root", str(project), "services", "--flow", "edit", "--validate-bindings"]
        )
        == 2
    )
    assert "vlm: its resources block is invalid" in capsys.readouterr().err


def test_prelaunch_refuses_an_arm_of_another_flow(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = [
        "--project-root",
        str(project),
        "services",
        "--flow",
        "edit",
        "--arm",
        _ARM,
        "--validate-bindings",
    ]
    assert vfp.main(argv) == 2
    captured = capsys.readouterr()
    assert f"arm {_ARM} does not belong to flow edit" in captured.err
    assert not captured.out


def _render_placement_arm(project: Path, spec: vfp.FlowProfileSpec) -> dict[str, Any]:
    return vfp.render_arm(
        project,
        spec,
        _PLACEMENT_ARM,
        base_config=fixture_data.BASE_CONFIG,
        run_dir=fixture_data.RUN_DIR,
    )


def test_render_refuses_over_card_editor_added_by_arm(project: Path) -> None:
    spec = fixture_data._spec()
    fixture_data._reports(project, spec)
    assert "qwen" not in spec.flows["edit"].gpu_members
    _set_budget(
        project / fixture_data.BASE_CONFIG,
        spec.gpu_roster.members["qwen"].path,
        fixture_data.CARD_BYTES,
    )

    with pytest.raises(vfp.FlowProfileError, match="qwen: its workers' budget plus reserve"):
        _render_placement_arm(project, spec)

    tag = f"vast-arm-{_PLACEMENT_ARM}"
    assert not (project / spec.arm_plan_directory / f"{_PLACEMENT_ARM}.json").exists()
    assert not (project / vfp.arm_output(tag, "config")).exists()
    assert not (project / vfp.arm_output(tag, "preflight")).exists()


@pytest.mark.parametrize("literal", [False, True], ids=["flow-reference", "arm-output"])
def test_prelaunch_charges_actual_editor_added_by_arm(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    literal: bool,
) -> None:
    raw = copy.deepcopy(fixture_data.RAW_SPEC)
    if literal:
        raw["services"]["qwen"]["config"] = vfp.arm_output(f"vast-arm-{_PLACEMENT_ARM}", "config")
    spec = fixture_data._spec(raw)
    (project / vfp.DEFAULT_SPEC).write_text(json.dumps(raw), encoding="utf-8")
    fixture_data._reports(project, spec)
    _render(project, spec, "edit")
    arm = _render_placement_arm(project, spec)
    assert arm["status"] == "rendered"
    assert arm["gpu_roster"]["members"].keys() == {*spec.flows["edit"].gpu_members, "qwen"}
    argv = [
        "--project-root",
        str(project),
        "services",
        "--flow",
        "edit",
        "--arm",
        _PLACEMENT_ARM,
        "--validate-bindings",
    ]
    monkeypatch.setattr(vfp, "os", SimpleNamespace(environ={}))
    monkeypatch.setattr(vfp, "foreign_credential_findings", lambda *_args: [])
    assert vfp.main(argv) == 0
    assert "qwen-image-editor" in capsys.readouterr().out
    _set_budget(
        project / arm["documents"]["config"],
        spec.gpu_roster.members["qwen"].path,
        fixture_data.CARD_BYTES,
    )

    assert vfp.main(argv) == 2
    captured = capsys.readouterr()
    assert "qwen: its workers' budget plus reserve" in captured.err
    assert not captured.out
    assert _render_placement_arm(project, spec)["status"] == "rendered"
    assert vfp.main(argv) == 0


def test_dino_listener_cannot_be_omitted_from_parent_roster(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    raw = copy.deepcopy(fixture_data.RAW_SPEC)
    raw["flows"]["generation"]["gpu_members"].remove("dino")
    spec = fixture_data._spec(raw)
    fixture_data._reports(project, spec)
    _render(project, spec, "generation")
    runtime = project / spec.documents[spec.flows["generation"].config_doc].output
    published = runtime.read_bytes()
    member = spec.gpu_roster.members["dino"]
    service = spec.documents["dino-service"]
    _set_budget(project / service.output, member.path, fixture_data.CARD_BYTES)
    spec_path = project / vfp.DEFAULT_SPEC
    spec_path.write_text(json.dumps(raw), encoding="utf-8")
    monkeypatch.setattr(vfp, "foreign_credential_findings", lambda *_args: [])
    assert (
        vfp.main(
            [
                "--project-root",
                str(project),
                "services",
                "--flow",
                "generation",
                "--validate-bindings",
            ]
        )
        == 2
    )
    captured = capsys.readouterr()
    assert "dino: its workers' budget plus reserve" in captured.err
    assert not captured.out

    raw["documents"]["dino-service"]["set"][f"{member.path}.gpu_vram_budget_bytes"] = (
        f"{{0: {fixture_data.CARD_BYTES}}}"
    )
    with pytest.raises(vfp.FlowProfileError, match="dino: its workers' budget plus reserve"):
        _render(project, fixture_data._spec(raw), "generation")
    assert runtime.read_bytes() == published


def test_render_charges_published_dino_service_added_by_arm(project: Path) -> None:
    raw = copy.deepcopy(fixture_data.RAW_SPEC)
    raw["arms"][_PLACEMENT_ARM]["services"].append("dino")
    spec = fixture_data._spec(raw)
    fixture_data._reports(project, spec)
    vfp.render_services(
        vfp.RenderContext(project, spec, fixture_data.BASE_CONFIG, fixture_data.RUN_DIR, {}),
        ["dino-service"],
        knowledge_consumers={},
        knowledge_drafts={},
    )
    member = spec.gpu_roster.members["dino"]
    service = spec.documents["dino-service"]
    _set_budget(project / service.output, member.path, fixture_data.CARD_BYTES)

    with pytest.raises(vfp.FlowProfileError, match="dino: its workers' budget plus reserve"):
        _render_placement_arm(project, spec)


@pytest.mark.parametrize("literal", ["listener", "claim"])
def test_named_and_literal_sources_bind_to_the_current_service_profile(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], literal: str
) -> None:
    raw = copy.deepcopy(fixture_data.RAW_SPEC)
    output = raw["documents"]["dino-service"]["output"]
    if literal == "listener":
        raw["services"]["dino"]["config"] = output
    else:
        raw["gpu_roster"]["members"]["dino"]["source"].update(doc=None, file=output)
    spec = fixture_data._spec(raw)
    fixture_data._reports(project, spec)
    member = spec.gpu_roster.members["dino"]
    profile = project / output
    stale = _set_budget(profile, member.path, fixture_data.CARD_BYTES)
    (project / vfp.DEFAULT_SPEC).write_text(json.dumps(raw), encoding="utf-8")

    _render(project, spec, "generation")
    assert profile.read_bytes() != stale  # This invocation produced the shared service profile.
    monkeypatch.setattr(vfp, "os", SimpleNamespace(environ={}))
    monkeypatch.setattr(vfp, "foreign_credential_findings", lambda *_args: [])
    argv = [
        "--project-root",
        str(project),
        "services",
        "--flow",
        "generation",
        "--validate-bindings",
    ]
    assert vfp.main(argv) == 0
    assert output in capsys.readouterr().out

    _set_budget(profile, member.path, fixture_data.CARD_BYTES)
    assert vfp.main(argv) == 2
    captured = capsys.readouterr()
    assert "dino: its workers' budget plus reserve" in captured.err
    assert not captured.out


def test_render_refuses_same_service_bytes_at_a_different_profile_path(project: Path) -> None:
    raw = copy.deepcopy(fixture_data.RAW_SPEC)
    output = raw["documents"]["dino-service"]["output"]
    other = "configs/evaluation/dino-copy.local.yaml"
    (project / other).write_bytes((project / output).read_bytes())
    raw["services"]["dino"]["config"] = other
    spec = fixture_data._spec(raw)
    fixture_data._reports(project, spec)

    with pytest.raises(vfp.FlowProfileError, match="needs a unique roster resource source"):
        _render(project, spec, "generation")


def test_render_refuses_duplicate_inherited_roster_resource_source(project: Path) -> None:
    raw = copy.deepcopy(fixture_data.RAW_SPEC)
    members = raw["gpu_roster"]["members"]
    members["vlm-alias"] = copy.deepcopy(members["vlm"])
    raw["flows"]["edit"]["gpu_members"].append("vlm-alias")
    spec = fixture_data._spec(raw)
    fixture_data._reports(project, spec)

    with pytest.raises(
        vfp.FlowProfileError, match="lists the same GPU resource source more than once"
    ):
        _render(project, spec, "edit")


@pytest.mark.parametrize("state", ["fits", "over-card", "missing"])
def test_main_render_reads_the_published_service_outside_its_build_set(
    project: Path, state: str
) -> None:
    raw = copy.deepcopy(fixture_data.RAW_SPEC)
    raw["flows"]["generation"]["service_documents"].remove("dino-service")
    spec = fixture_data._spec(raw)
    fixture_data._reports(project, spec)
    output = spec.documents["dino-service"].output
    profile = project / output
    if state == "fits":
        existing = profile.read_bytes()
        _render(project, spec, "generation")
        assert profile.read_bytes() == existing
        return
    if state == "over-card":
        _set_budget(profile, spec.gpu_roster.members["dino"].path, fixture_data.CARD_BYTES)
        reason = "dino: its workers' budget plus reserve"
    else:
        profile.unlink()
        reason = "unreadable as a profile"

    with pytest.raises(vfp.FlowProfileError, match=reason):
        _render(project, spec, "generation")
    flow = spec.flows["generation"]
    assert not (project / spec.documents[flow.config_doc].output).exists()
    assert not (project / spec.documents[flow.preflight_doc].output).exists()


def test_arm_reads_named_parent_editor_profile_separately_from_staged_runtime(
    project: Path,
) -> None:
    raw = copy.deepcopy(fixture_data.RAW_SPEC)
    raw["services"]["flux"]["config"] = "edit-config"
    raw["gpu_roster"]["members"]["flux"]["source"]["doc"] = "edit-config"
    spec = fixture_data._spec(raw)
    fixture_data._reports(project, spec)
    _render(project, spec, "edit")
    _set_budget(
        project / spec.documents["edit-config"].output,
        spec.gpu_roster.members["flux"].path,
        fixture_data.CARD_BYTES,
    )

    with pytest.raises(vfp.FlowProfileError, match="flux: its workers' budget plus reserve"):
        _render_placement_arm(project, spec)


def test_arm_cannot_stage_runtime_at_its_parent_destination(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = fixture_data._spec()
    fixture_data._reports(project, spec)
    _render(project, spec, "edit")
    real_resolve = vfp.resolve_in_root
    arm_output = vfp.arm_output(f"vast-arm-{_PLACEMENT_ARM}", "config")
    parent_output = spec.documents["edit-config"].output
    published = (project / parent_output).read_bytes()

    def resolve(root: Path, path: str) -> Path:
        # A resolution double for a root-contained link from the arm output to its parent.
        return real_resolve(root, parent_output if path == arm_output else path)

    monkeypatch.setattr(vfp, "resolve_in_root", resolve)
    with pytest.raises(vfp.FlowProfileError, match="shared by document edit-config and arm"):
        _render_placement_arm(project, spec)
    assert not (project / arm_output).exists()
    assert (project / parent_output).read_bytes() == published


def test_identical_parent_and_arm_output_refuse_before_render_and_launch(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = copy.deepcopy(fixture_data.RAW_SPEC)
    raw["services"]["flux"]["config"] = "edit-config"
    raw["gpu_roster"]["members"]["flux"]["source"]["doc"] = "edit-config"
    original = fixture_data._spec(raw)
    fixture_data._reports(project, original)
    _render(project, original, "edit")
    tag = f"vast-arm-{_PLACEMENT_ARM}"
    output = vfp.arm_output(tag, "config")
    parent = project / output
    fitting = (project / original.documents["edit-config"].output).read_bytes()
    parent.write_bytes(fitting)
    published = _set_budget(
        parent, original.gpu_roster.members["flux"].path, fixture_data.CARD_BYTES
    )
    raw["documents"]["edit-config"]["output"] = output
    (project / vfp.DEFAULT_SPEC).write_text(json.dumps(raw), encoding="utf-8")
    collision = fixture_data._spec(raw)

    message = "shared by document edit-config and arm placement-replan runtime"
    with pytest.raises(vfp.FlowProfileError, match=message):
        _render_placement_arm(project, collision)
    assert parent.read_bytes() == published
    assert not (project / collision.arm_plan_directory / f"{_PLACEMENT_ARM}.json").exists()
    assert not (project / vfp.arm_output(tag, "preflight")).exists()

    # Ownership also blocks launch when every GPU claim fits.
    parent.write_bytes(fitting)
    monkeypatch.setattr(vfp, "os", SimpleNamespace(environ={}))
    monkeypatch.setattr(vfp, "foreign_credential_findings", lambda *_args: [])
    argv = [
        "--project-root",
        str(project),
        "services",
        "--flow",
        "edit",
        "--arm",
        _PLACEMENT_ARM,
        "--validate-bindings",
    ]
    assert vfp.main(argv) == 2
    captured = capsys.readouterr()
    assert message in captured.err
    assert not captured.out
    assert parent.read_bytes() == fitting


def test_selected_service_output_collision_refuses_before_any_shared_write(project: Path) -> None:
    raw = copy.deepcopy(fixture_data.RAW_SPEC)
    original = fixture_data._spec(raw)
    fixture_data._reports(project, original)
    _render(project, original, "generation")
    knowledge = project / original.documents["knowledge-service"].output
    knowledge.write_bytes(knowledge.read_bytes() + b"# Preserve previous service bytes\n")
    previous_knowledge = knowledge.read_bytes()
    output = vfp.arm_output(f"vast-arm-{_ARM}", "config")
    service = project / output
    service.write_bytes((project / original.documents["dino-service"].output).read_bytes())
    previous_service = _set_budget(
        service, original.gpu_roster.members["dino"].path, fixture_data.CARD_BYTES
    )
    raw["documents"]["dino-service"]["output"] = output
    collision = fixture_data._spec(raw)

    with pytest.raises(vfp.FlowProfileError, match="shared by document dino-service and arm"):
        _render(project, collision, "generation")
    assert knowledge.read_bytes() == previous_knowledge
    assert service.read_bytes() == previous_service


def test_canonical_sibling_preflight_collision_preserves_owned_bytes(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = fixture_data._spec()
    fixture_data._reports(project, spec)
    first = vfp.arm_output(f"vast-arm-{_PLACEMENT_ARM}", "preflight")
    other = vfp.arm_output("vast-arm-add-editor-placed", "preflight")
    sibling = project / other
    sibling.write_bytes(b"existing sibling preflight\n")
    real_resolve = vfp.resolve_in_root

    def resolve(root: Path, path: str) -> Path:
        # Model a canonical alias between two generated outputs without changing their spelling.
        return real_resolve(root, other if path == first else path)

    monkeypatch.setattr(vfp, "resolve_in_root", resolve)
    with pytest.raises(vfp.FlowProfileError, match=r"shared by arm .+ preflight and arm"):
        _render_placement_arm(project, spec)
    assert sibling.read_bytes() == b"existing sibling preflight\n"
    assert not (project / spec.arm_plan_directory / f"{_PLACEMENT_ARM}.json").exists()


def test_arm_output_hardlinked_to_another_owner_refuses_before_write(project: Path) -> None:
    spec = fixture_data._spec()
    fixture_data._reports(project, spec)
    _render(project, spec, "edit")
    parent = project / spec.documents["edit-config"].output
    published = parent.read_bytes()
    candidate = project / vfp.arm_output(f"vast-arm-{_PLACEMENT_ARM}", "config")
    candidate.hardlink_to(parent)

    with pytest.raises(vfp.FlowProfileError, match="shared by document edit-config and arm"):
        _render_placement_arm(project, spec)
    assert parent.read_bytes() == candidate.read_bytes() == published


def test_render_refuses_selected_service_profile_link_outside_project(project: Path) -> None:
    raw = copy.deepcopy(fixture_data.RAW_SPEC)
    raw["services"]["dino"]["config"] = "configs/alias/dino.yaml"
    raw["gpu_roster"]["members"]["dino"]["source"].update(doc=None, file="configs/alias/dino.yaml")
    spec = fixture_data._spec(raw)
    fixture_data._reports(project, spec)
    outside = project.parent / "outside-profile"
    outside.mkdir()
    (outside / "dino.yaml").write_bytes(
        (project / spec.documents["dino-service"].output).read_bytes()
    )
    link = project / "configs/alias"
    link_directory(link, outside)
    try:
        with pytest.raises(vfp.FlowProfileError, match=r"GPU roster profile path .* is invalid"):
            _render(project, spec, "generation")
    finally:
        remove_link(link)


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    drift=st.sampled_from(
        [
            "exact",
            "file-alias",
            "missing",
            "wrong-document",
            "wrong-file",
            "wrong-path",
            "ambiguous",
        ]
    )
)
def test_dino_listener_requires_a_unique_exact_resource_source(project: Path, drift: str) -> None:
    # The fixture files are read-only across examples. Each example creates a distinct spec.
    raw = copy.deepcopy(fixture_data.RAW_SPEC)
    members = raw["gpu_roster"]["members"]
    claim = members.pop("dino")
    for flow in raw["flows"].values():
        flow["gpu_members"] = [member for member in flow["gpu_members"] if member != "dino"]
    if drift != "missing":
        members["independent-claim-name"] = claim
    dino_output = raw["documents"]["dino-service"]["output"]
    if drift == "file-alias":
        claim["source"].update(doc=None, file=dino_output)
    elif drift == "wrong-document":
        claim["source"]["doc"] = "@flow"
    elif drift == "wrong-file":
        claim["source"].update(doc=None, file="configs/services/dino-h200.example.yaml")
    elif drift == "wrong-path":
        claim["source"]["path"] = "other.resources"
    elif drift == "ambiguous":
        alias = copy.deepcopy(claim)
        alias["source"].update(doc=None, file=dino_output)
        members["another-claim"] = alias

    spec = fixture_data._spec(raw)
    flow_id = "generation"
    context = vfp.RenderContext(project, spec, fixture_data.BASE_CONFIG, fixture_data.RUN_DIR, {})
    built = vfp.build_document(
        project,
        spec.documents[spec.flows[flow_id].config_doc],
        base_config=fixture_data.BASE_CONFIG,
    )
    if drift in {"exact", "file-alias"}:
        result = vfp.check_gpu_roster(context, flow_id, built)
        assert "independent-claim-name" in result["members"]
    else:
        with pytest.raises(vfp.FlowProfileError, match="needs a unique roster resource source"):
            vfp.check_gpu_roster(context, flow_id, built)


@settings(max_examples=12, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(offset=st.integers(min_value=-1_000_000, max_value=1_000_000))
@example(offset=0)
@example(offset=1)
def test_roster_uses_the_runtime_claim_at_the_card_boundary(project: Path, offset: int) -> None:
    # The shared fixture is read-only. Each example builds a new document and context.
    spec = fixture_data._spec()
    flow = spec.flows["edit"]
    context = vfp.RenderContext(project, spec, fixture_data.BASE_CONFIG, fixture_data.RUN_DIR, {})
    document = vfp.build_document(
        project, spec.documents[flow.config_doc], base_config=fixture_data.BASE_CONFIG
    )
    admitted = vfp.check_gpu_roster(context, flow.flow_id, document)
    members = admitted["members"]
    other_idle = sum(row["idle_bytes"] for member, row in members.items() if member != "flux")
    resources: dict[str, Any] = vfp.lookup(document, spec.gpu_roster.members["flux"].path)
    assert resources["workers_per_gpu"] == 1  # This checkout's synthetic roster fixture.
    required = admitted["vram_total_bytes"] - other_idle + offset
    resources["gpu_vram_budget_bytes"][0] = required - resources["gpu_reserve_bytes"]

    if offset > 0:
        with pytest.raises(vfp.FlowProfileError, match="does not fit GPU 0"):
            vfp.check_gpu_roster(context, flow.flow_id, document)
    else:
        after = vfp.check_gpu_roster(context, flow.flow_id, document)
        assert after["members"]["flux"]["need_bytes"] == required

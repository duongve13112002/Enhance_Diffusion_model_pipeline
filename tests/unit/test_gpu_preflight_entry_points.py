"""The shared GPU preflight is step 1 of every GPU entry point (R3-GPU-PREFLIGHT, decision 337(2)).

These tests use the real ``enforce_preflight`` (never the labelled gate double of
``gpu_preflight_support``) and run unowned: no autouse fixture of ``conftest.py`` selects this
file, so a precision owner can never be supplied by a fixture (LESSONS_LEARNED, 2026-10-14 SAM
dump). Nothing here loads a model, starts a service or calls a paid API.
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import importlib.util
import json
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from image_correction import gpu_preflight
from image_correction.gpu_lease import GpuLeaseConflictError
from image_correction.gpu_preflight import RUN_KINDS, _calls_precision_owner
from image_correction.gpu_preflight_profile import load_preflight_profile
from image_correction.paths import ProjectPaths
from tests.support.tracked_configs import copy_tracked_tree, tracked_configs
from tests.unit.test_gpu_preflight import Doubles, rows

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
EXAMPLES = ROOT / "configs" / "preflight"
MISSING_PROFILE = "configs/preflight/absent-for-test.yaml"

GATE_CALLS = frozenset({"enforce_preflight", "_preflight_refusal", "_require_preflight"})

# script -> (function holding the gate, calls that load a model, start a service or pay)
GATES: dict[str, tuple[str, frozenset[str]]] = {
    "sam_count_dump.py": (
        "command_run",
        frozenset({"run_dump", "load_runtime_settings", "load_source_report"}),
    ),
    "count_verifier_qualification.py": (
        "command_run",
        frozenset({"qwen_visual_verifier_from_settings", "run_qualification", "route_identity"}),
    ),
    "generation_batch_measure.py": (
        "run",
        frozenset({"load_runtime_settings", "AsyncImageGenerationClient", "measure"}),
    ),
    "qwen21_generation_smoke.py": (
        "run",
        frozenset({"load_runtime_settings", "AsyncImageGenerationClient", "mkdir"}),
    ),
    "qwen21_condition_size_compare.py": ("main", frozenset({"compare"})),
    "wp10_vlm_live_requalification.py": (
        "command_stages",
        frozenset(
            {
                "load_runtime_settings",
                "requirement_audit_runtime_from_settings",
                "visual_pipeline_verifier_from_settings",
                "correction_store_from_runtime",
            }
        ),
    ),
    "wp13_qwen_live.py": (
        "command_run",
        frozenset({"load_runtime_settings", "_gpu_snapshot", "_plan", "mkdir", "_reserve_heldout"}),
    ),
    "wp8_editor_comparison.py": (
        "cmd_run_phase",
        frozenset({"production_context", "run_live_phase", "load_live_inputs", "_logs_directory"}),
    ),
    "r3_e2e/run_generation_e2e.py": ("main", frozenset({"run_live"})),
    "r3_e2e/generate_count_sets.py": ("run", frozenset({"generate_live"})),
    "r3_ocr/ocr_live_round.py": ("front_command", frozenset({"run_front_round"})),
}


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _called(node: ast.AST) -> str | None:
    if not isinstance(node, ast.Call):
        return None
    target = node.func
    return target.id if isinstance(target, ast.Name) else getattr(target, "attr", None)


def _tree(script: str) -> ast.Module:
    return ast.parse((SCRIPTS / script).read_text(encoding="utf-8"))


# --- coverage: every registered run kind has an entry point and a tracked example ------------


def test_every_registered_run_kind_has_exactly_one_gated_entry_point() -> None:
    kinds: dict[str, list[str]] = {}
    for script in GATES:
        for node in ast.walk(_tree(script)):
            if _called(node) == "RunBinding":
                first = node.args[0] if node.args else None  # type: ignore[attr-defined]
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    kinds.setdefault(first.value, []).append(script)
    assert {kind: len(found) for kind, found in kinds.items()} == dict.fromkeys(RUN_KINDS, 1)


@pytest.mark.parametrize("script", sorted(GATES))
def test_the_gate_runs_before_any_model_load_server_start_or_paid_call(script: str) -> None:
    function, heavy = GATES[script]
    holder = next(
        node
        for node in ast.walk(_tree(script))
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == function
    )
    nodes = [n for n in ast.walk(holder) if hasattr(n, "lineno")]
    gates = [n.lineno for n in nodes if _called(n) in GATE_CALLS]
    assert gates, f"{script}:{function} does not call the preflight"
    first_gate = min(gates)
    early = sorted(
        (n.lineno, _called(n))  # type: ignore[attr-defined]
        for n in ast.walk(holder)
        if _called(n) in heavy and n.lineno < first_gate  # type: ignore[attr-defined]
    )
    assert early == [], f"{script}:{function} reaches {early} before the preflight"
    assert any(_called(n) in heavy for n in ast.walk(holder)), "the heavy-call list is stale"


@pytest.mark.parametrize("kind", sorted(RUN_KINDS))
def test_each_run_kind_has_a_tracked_enabled_example_that_uses_the_full_hash_check(
    kind: str,
) -> None:
    loaded = load_preflight_profile(ProjectPaths(ROOT), f"configs/preflight/{kind}.example.yaml")
    profile = loaded.profile
    assert profile.run_kind == kind and profile.enabled is True
    assert profile.artifact_check == "full"
    assert set(profile.artifact_groups) <= RUN_KINDS[kind].groups
    assert bool(profile.gpu.gpu_ids) == RUN_KINDS[kind].local_gpu
    # A run with a local model fails closed on a missing smi; an HTTP client has no GPU to read.
    assert profile.gpu.nvidia_smi == ("required" if RUN_KINDS[kind].local_gpu else "optional")


def test_there_is_no_example_without_a_run_kind() -> None:
    names = {
        path.name.removesuffix(".example.yaml")
        for path in tracked_configs(ROOT, "*.yaml", subdir="configs/preflight", recursive=False)
    }
    assert names == set(RUN_KINDS)


# --- precision: the run script owns it, and no fixture supplies it ---------------------------


@pytest.mark.parametrize(
    "owner", sorted({name for spec in RUN_KINDS.values() for name in spec.precision_owners})
)
def test_every_registered_precision_owner_module_calls_the_owner_function(owner: str) -> None:
    source = (ROOT / "src" / "image_correction" / f"{owner}.py").read_text(encoding="utf-8")
    assert _calls_precision_owner(source), f"{owner} does not call the precision owner"


def test_no_conftest_fixture_owns_precision_for_these_tests() -> None:
    conftest = (ROOT / "tests" / "conftest.py").read_text(encoding="utf-8")
    for name in ("test_gpu_preflight.py", "test_gpu_preflight_entry_points.py"):
        assert name not in conftest


# --- real gate: a missing or refused preflight profile stops the run before any load ---------


def _must_not_run(name: str) -> Any:
    def refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError(f"{name} ran before the preflight")

    return refuse


def test_generation_batch_measure_refuses_without_a_profile_before_any_load(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    gate = f"runs/gate-test-{uuid.uuid4().hex}"
    script = _load("gpu_gate_batch_measure", SCRIPTS / "generation_batch_measure.py")
    monkeypatch.setattr(script, "load_runtime_settings", _must_not_run("load_runtime_settings"))
    monkeypatch.setattr(script, "AsyncImageGenerationClient", _must_not_run("client"))
    arguments = SimpleNamespace(
        project_root=str(ROOT),
        config="configs/qwen-image-2-1.example.yaml",
        output=f"{gate}/measure.json",
        preflight_profile=None,
    )
    assert asyncio.run(script.run(arguments)) == gpu_preflight.EXIT_REFUSED
    assert "preflight_profile_required" in capsys.readouterr().err
    arguments.preflight_profile = MISSING_PROFILE
    assert asyncio.run(script.run(arguments)) == gpu_preflight.EXIT_REFUSED
    assert "preflight_profile_unreadable" in capsys.readouterr().err
    assert not (ROOT / gate).exists()


def test_qwen21_generation_smoke_refuses_without_a_profile_and_creates_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    gate = f"runs/gate-test-{uuid.uuid4().hex}"
    script = _load("gpu_gate_qwen21_smoke", SCRIPTS / "qwen21_generation_smoke.py")
    monkeypatch.setattr(script, "load_runtime_settings", _must_not_run("load_runtime_settings"))
    monkeypatch.setattr(script, "AsyncImageGenerationClient", _must_not_run("client"))
    arguments = SimpleNamespace(
        project_root=str(ROOT),
        config=["configs/qwen-image-2-1.example.yaml"],
        output=f"{gate}/smoke",
        prompt="x",
        enhanced_prompt=None,
        generator=None,
        count=1,
        preflight_profile=None,
    )
    assert asyncio.run(script.run(arguments)) == gpu_preflight.EXIT_REFUSED
    assert "preflight_profile_required" in capsys.readouterr().err
    assert not (ROOT / gate).exists()


def test_condition_size_compare_refuses_the_gpu_mode_without_a_profile_by_name(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], project_tmp: Path
) -> None:
    script = _load("gpu_gate_condition_size", SCRIPTS / "qwen21_condition_size_compare.py")
    monkeypatch.setattr(script, "compare", _must_not_run("compare"))
    gpu_mode = [
        "--project-root", str(_isolated_root(project_tmp)),
        "--config", "configs/qwen-image-2-1.example.yaml",
        "--route-id", "r",
        "--source", "runs/x.png",
        "--prompt-file", "runs/p.txt",
        "--output-directory", "runs/gate-test/compare",
        "--seed", "1",
        "--sample-interval-seconds", "1",
    ]  # fmt: skip
    assert script.main(gpu_mode) == gpu_preflight.EXIT_REFUSED
    assert "preflight_profile_required" in capsys.readouterr().err
    # The CPU-only lookup needs no profile and never reaches the gate.
    assert script.main(["--preflight-size", "1024", "1024"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "representable"


def test_sam_count_dump_refuses_without_a_profile_before_the_runtime_profile_is_read(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], project_tmp: Path
) -> None:
    import image_correction.config as config
    import image_correction.sam_count_dump as dump

    script = _load("gpu_gate_sam_count_dump", SCRIPTS / "sam_count_dump.py")
    monkeypatch.setattr(config, "load_runtime_settings", _must_not_run("load_runtime_settings"))
    monkeypatch.setattr(dump, "run_dump", _must_not_run("run_dump"))
    common = [
        "--project-root", str(_isolated_root(project_tmp)),
        "--config", "configs/evaluation/r3-sam-count-sweep.example.yaml",
        "--confirm-live",
    ]  # fmt: skip
    with pytest.raises(SystemExit) as raised:  # argparse: --preflight-profile is required
        script.main(common)
    assert raised.value.code == 2
    assert "--preflight-profile" in capsys.readouterr().err
    assert (
        script.main([*common, "--preflight-profile", MISSING_PROFILE]) == gpu_preflight.EXIT_REFUSED
    )
    assert "preflight_profile_unreadable" in capsys.readouterr().err


def test_wp8_collects_the_selected_route_profiles_and_refuses_a_failed_preflight(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    script = _load("gpu_gate_wp8", SCRIPTS / "wp8_editor_comparison.py")
    routes = [
        SimpleNamespace(
            family=script.EditorFamily.SDXL, runtime_profile="a", reference_profile=None
        ),
        SimpleNamespace(
            family=script.EditorFamily.SDXL, runtime_profile="a", reference_profile="b"
        ),
    ]
    run = SimpleNamespace(settings=SimpleNamespace(active_routes=routes))
    seen: list[Any] = []

    def refused(root: Path, profile: Any, binding: Any, **_: Any) -> int | None:
        seen.append((profile, binding))
        return None if profile == "ok" else gpu_preflight.EXIT_REFUSED

    monkeypatch.setattr(script, "enforce_preflight", refused)
    arguments = argparse.Namespace(preflight_profile="ok", family=None)
    script._require_preflight(arguments, ROOT, run)
    assert seen[0][1].runtime_profiles == ("a", "b") and seen[0][1].run_kind == (
        "wp8_editor_comparison"
    )
    # Decision 636 / PM Q4: unloadable profiles bind no GPU list; their rows name the failure.
    assert seen[0][1].gpu_ids is None
    arguments.preflight_profile = "bad"
    with pytest.raises(script.WP8EvaluationError, match="GPU preflight failed"):
        script._require_preflight(arguments, ROOT, run)


# --- resume identity of the count-set generator ----------------------------------------------


def test_the_count_set_generator_resumes_only_its_own_set(project_tmp: Path) -> None:
    script = _load("gpu_gate_count_sets", SCRIPTS / "r3_e2e" / "generate_count_sets.py")
    paths = ProjectPaths(project_tmp)
    plan = SimpleNamespace(set_id="set-a")
    layout = script.layout_of(plan)
    check = script._resume_identity(paths, plan, layout)
    images = project_tmp / layout.images_dir
    images.mkdir(parents=True)
    (images / "one.png").write_bytes(b"x")
    # Images without a manifest of this run are not "the same run".
    assert "records none" in (check(images) or "")
    manifest = project_tmp / layout.manifest
    script.write_manifest(
        manifest, script.GENERATION_MANIFEST_SCHEMA, "set-a", {"one": {"sha256": "0" * 64}}
    )
    assert check(images) is None
    other = script._resume_identity(paths, SimpleNamespace(set_id="set-b"), layout)
    assert "belongs to set 'set-a'" in (other(images) or "")


def test_the_count_set_generator_continues_an_existing_output_only_under_resume(
    project_tmp: Path,
) -> None:
    script = _load("gpu_gate_count_sets_resume", SCRIPTS / "r3_e2e" / "generate_count_sets.py")
    paths = ProjectPaths(project_tmp)
    layout = script.layout_of(SimpleNamespace(set_id="set-a"))
    refuse = script._require_resume_for_existing_output
    refuse(paths, layout, SimpleNamespace(resume=False))  # an absent output is a fresh run
    images = project_tmp / layout.images_dir
    images.mkdir(parents=True)
    refuse(paths, layout, SimpleNamespace(resume=False))  # an empty directory is fresh too
    (images / "one.png").write_bytes(b"x")
    with pytest.raises(script.PlanError, match="pass --resume"):
        refuse(paths, layout, SimpleNamespace(resume=False))
    refuse(paths, layout, SimpleNamespace(resume=True))
    required = ["--project-root", ".", "--plan", "plan.csv", "--resource-config", "resources.yaml"]
    parser = script._parser()
    assert parser.parse_args(required).resume is False
    assert parser.parse_args([*required, "--resume"]).resume is True


def test_the_preflight_refuses_a_non_empty_count_set_output_unless_resume_names_its_set(
    project_tmp: Path,
) -> None:
    script = _load("gpu_gate_count_sets_fresh", SCRIPTS / "r3_e2e" / "generate_count_sets.py")

    plan = SimpleNamespace(set_id="set-a")
    layout = script.layout_of(plan)
    images = project_tmp / layout.images_dir
    images.mkdir(parents=True)
    (images / "one.png").write_bytes(b"x")
    (project_tmp / "configs" / "preflight").mkdir(parents=True)
    for relative in ("configs/services/editor-sdxl.example.yaml",):
        (project_tmp / relative).parent.mkdir(parents=True, exist_ok=True)
        (project_tmp / relative).write_bytes((ROOT / relative).read_bytes())
    profile = "configs/preflight/p.yaml"
    example = "configs/preflight/r3_e2e_count_sets.example.yaml"
    document = load_preflight_profile(ProjectPaths(ROOT), example)
    assert document.profile.run_kind == "r3_e2e_count_sets"
    text = yaml.safe_load((ROOT / example).read_text(encoding="utf-8"))
    text["outputs"] = [layout.images_dir]
    (project_tmp / profile).write_text(yaml.safe_dump(text), encoding="utf-8")

    def binding_for(resume: bool) -> gpu_preflight.RunBinding:
        return gpu_preflight.RunBinding(
            "r3_e2e_count_sets",
            document.profile.runtime_profiles,
            (layout.images_dir,),
            groups=("editor_local",),
            gpu_ids=gpu_preflight.runtime_gpu_ids(
                project_tmp, document.profile.runtime_profiles, ("editor_local",)
            ),
            resume=resume,
            resume_identity=script._resume_identity(ProjectPaths(project_tmp), plan, layout),
        )

    doubles = Doubles()
    fresh = gpu_preflight.run_preflight(
        project_tmp, profile, binding_for(False), probes=doubles.probes()
    )
    assert "output_not_fresh" in rows(fresh)["outputs"].detail
    resumed = gpu_preflight.run_preflight(
        project_tmp, profile, binding_for(True), probes=doubles.probes()
    )
    assert "output_resume_identity_mismatch" in rows(resumed)["outputs"].detail
    assert "records none of set 'set-a'" in rows(resumed)["outputs"].detail
    script.write_manifest(
        project_tmp / layout.manifest,
        script.GENERATION_MANIFEST_SCHEMA,
        "set-a",
        {"one": {"sha256": "0" * 64}},
    )
    own = gpu_preflight.run_preflight(
        project_tmp, profile, binding_for(True), probes=doubles.probes()
    )
    assert rows(own)["outputs"].status == "pass", own.render()


# --- the standalone script --------------------------------------------------------------------


def _isolated_root(project_tmp: Path) -> Path:
    """A throwaway project root holding only the tracked ``configs/`` tree.

    The standalone script checks fresh outputs, key files and paths under its project root, so
    running it on the repository would read whatever evidence a checkout holds (``runs/``,
    ``models/``, ``.tmp``): the result must not depend on that state.
    """

    root = project_tmp / "isolated"
    copy_tracked_tree(ROOT, root)
    return root


def _with_doubles(monkeypatch: pytest.MonkeyPatch, **changes: Any) -> None:
    """Labelled doubles for the artifact, GPU and lease probes; every other check is real."""

    original = gpu_preflight.run_preflight
    doubles = Doubles(**changes)
    monkeypatch.setattr(
        gpu_preflight,
        "run_preflight",
        lambda root, profile, binding, **_: original(
            root, profile, binding, probes=doubles.probes()
        ),
    )


@pytest.mark.parametrize(
    "kind",
    [
        "generation_batch_measure",
        "qwen21_generation_smoke",
        "r3_e2e_generation",
        "r3_e2e_count_sets",
        "qwen21_condition_size_compare",
    ],
)
def test_the_script_passes_a_tracked_example_profile_with_test_doubles(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    project_tmp: Path,
    kind: str,
) -> None:
    from image_correction.gpu_preflight_profile import load_preflight_profile as load

    example = f"configs/preflight/{kind}.example.yaml"
    for name in load(ProjectPaths(ROOT), example).profile.runtime_profiles:
        assert not name.endswith(".local.yaml"), "this example must use a tracked profile"
    _with_doubles(monkeypatch)
    script = _load("gpu_preflight_script", SCRIPTS / "gpu_preflight.py")
    root = _isolated_root(project_tmp)
    code = script.main(["--project-root", str(root), "--profile", example, "--run", kind])
    out = capsys.readouterr().out
    assert code == 0, out
    assert "PREFLIGHT PASS" in out and f"run={kind}" in out and "FAIL" not in out


def test_the_script_exits_non_zero_and_names_each_failed_check(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], project_tmp: Path
) -> None:
    script = _load("gpu_preflight_script_fail", SCRIPTS / "gpu_preflight.py")
    example = "configs/preflight/r3_e2e_count_sets.example.yaml"
    root = _isolated_root(project_tmp)
    arguments = ["--project-root", str(root), "--profile", example, "--run", "r3_e2e_count_sets"]
    _with_doubles(monkeypatch, lease=GpuLeaseConflictError("held"))
    assert script.main(arguments) == gpu_preflight.EXIT_REFUSED
    out = capsys.readouterr().out
    assert "gpu_lease_busy" in out and "PREFLIGHT FAIL" in out
    # A profile for another run kind is refused by name; so is a missing or local-only profile.
    assert script.main([*arguments[:-1], "wp13_qwen_live"]) == gpu_preflight.EXIT_REFUSED
    assert "run_kind_mismatch" in capsys.readouterr().out
    missing = [*arguments[:3], MISSING_PROFILE, *arguments[4:]]
    assert script.main(missing) == gpu_preflight.EXIT_REFUSED
    assert "preflight_profile_unreadable" in capsys.readouterr().out
    with pytest.raises(SystemExit) as raised:
        script.main([*arguments[:-1], "not_a_run_kind"])
    assert raised.value.code == 2


def test_every_local_gpu_entry_point_declares_the_gpus_it_runs_on() -> None:
    """The binding must carry the run's real GPU ids; an omitted keyword skips the lease check."""

    declared: dict[str, bool] = {}
    for script in GATES:
        for node in ast.walk(_tree(script)):
            if _called(node) != "RunBinding":
                continue
            first = node.args[0] if node.args else None  # type: ignore[attr-defined]
            if isinstance(first, ast.Constant) and RUN_KINDS[first.value].local_gpu:
                keywords = {item.arg for item in node.keywords}  # type: ignore[attr-defined]
                declared[first.value] = "gpu_ids" in keywords
    local = {name for name, spec in RUN_KINDS.items() if spec.local_gpu}
    assert declared == dict.fromkeys(local, True)

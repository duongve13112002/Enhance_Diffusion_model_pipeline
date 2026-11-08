"""CPU test doubles for the Qwen-only WP13 live driver; no process or model runs."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from image_correction.vlm_runtime import VlmRequestParameters, runtime_adapter
from scripts import wp13_qwen_live as runner
from tests.unit.gpu_preflight_support import DOUBLE_PROFILE, preflight_gate_passes


def plan_document(cases: str = "tests/fixtures/planner_tuning_wp13.json") -> dict[str, Any]:
    return {
        "schema_version": "wp13-run-plan/1",
        "base_profile": "configs/dev.yaml",
        "cases": cases,
        "case_schema": "planner-gold-wp13-v2",
        "request_timeout_seconds": 900.0,
        "max_input_bytes": 1048576,
        "max_source_pixels": 4096,
        "max_planner_attempts": 2,
        "gpu_probe_timeout_seconds": 5.0,
        "synthetic_source": {"width": 64, "height": 64, "fill": [128, 128, 128]},
    }


def write_run_plan(root: Path, cases: str, *, timeout: float = 900.0) -> str:
    path = root / "configs/evaluation/test-run-plan.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({**plan_document(cases), "request_timeout_seconds": timeout}), encoding="utf-8"
    )
    return path.relative_to(root).as_posix()


@pytest.fixture(autouse=True)
def no_live_spawn(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("CPU test reached a live process or GPU probe")

    monkeypatch.setattr(runner.subprocess, "run", forbidden)
    preflight_gate_passes(monkeypatch, runner)


def test_profile_is_fresh_seeded_and_qwen_only() -> None:
    base = yaml.safe_load((runner.ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    output = runner.ROOT / "runs/wp13-planner"
    fresh = runner.profile_payload(base, seed=73, label="cpu", output_root=output)
    assert fresh["vision"]["sampling_seed"] == 73
    assert fresh["vision"]["thinking"] is False
    assert fresh["vision"]["reasoning_evidence"]["output_directory"].endswith("/cpu/vlm-evidence")
    assert base["vision"]["sampling_seed"] is None
    fresh["requirement_planner"]["gemini_fallback"]["enabled"] = True
    with pytest.raises(runner.RunnerError, match="Gemini"):
        runner._no_gemini(fresh)
    fresh["requirement_planner"]["gemini_fallback"]["enabled"] = False
    fresh["vlm_diagnostic"]["enabled"] = True
    with pytest.raises(runner.RunnerError, match="Gemini"):
        runner._no_gemini(fresh)


def test_real_profile_request_seed_and_manifest_contract(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_root = runner.ROOT
    base = yaml.safe_load((project_root / "configs/dev.yaml").read_text(encoding="utf-8"))
    monkeypatch.setattr(runner, "ROOT", project_tmp)
    base_path = project_tmp / "configs/dev.yaml"
    base_path.parent.mkdir(parents=True)
    base_path.write_text(yaml.safe_dump(base), encoding="utf-8")
    output_root = project_tmp / "runs/wp13-cpu-contract"
    config = project_tmp / "configs/evaluation/wp13-cpu-contract.local.yaml"
    config.parent.mkdir(parents=True)
    profile = runner.profile_payload(base, seed=73, label="cpu-contract", output_root=output_root)
    config.write_text(yaml.safe_dump(profile), encoding="utf-8")
    resolved = runner.load_runtime_settings(config.relative_to(project_tmp), project_tmp)
    vision = resolved.settings.require_vision()
    parameters = vision.request_parameters("planner")
    assert type(parameters) is VlmRequestParameters
    assert profile["vision"]["sampling_seed"] == parameters.seed == 73
    assert runtime_adapter(vision.runtime).request_fields(parameters).wire_payload()["seed"] == 73

    cases = project_tmp / "tests/fixtures/planner_cpu_contract.json"
    cases.parent.mkdir(parents=True)
    cases.write_text(
        json.dumps(
            {
                "schema": "planner-gold-wp13-v2",
                "cases": [{"id": "cpu", "prompt": "A mug.", "format": "natural_language"}],
            }
        ),
        encoding="utf-8",
    )
    planner_source = project_tmp / "src/image_correction/requirement_planner.py"
    planner_source.parent.mkdir(parents=True)
    planner_source.write_bytes(
        (project_root / "src/image_correction/requirement_planner.py").read_bytes()
    )
    snapshot = {"status": "ok", "rows": ["0, CPU test double, 0 MiB, 8192 MiB"]}
    monkeypatch.setattr(runner, "_gpu_snapshot", lambda _timeout: snapshot)
    monkeypatch.setattr(
        runner,
        "requirement_audit_runtime_from_settings",
        lambda _resolved: SimpleNamespace(close=lambda: None),
    )

    async def stop_before_model(_runtime: Any, _invocation: Any, _timeout: float) -> Any:
        assert _timeout == 13.5
        raise RuntimeError("CPU model boundary")

    monkeypatch.setattr(runner, "_plan", stop_before_model)
    with pytest.raises(RuntimeError, match="CPU model boundary"):
        runner.command_run(
            argparse.Namespace(
                confirm_live=True,
                preflight_profile=DOUBLE_PROFILE,
                gpu_memory_tolerance_mib=64,
                config=config.relative_to(project_tmp).as_posix(),
                cases=cases.relative_to(project_tmp).as_posix(),
                run_plan=write_run_plan(
                    project_tmp, cases.relative_to(project_tmp).as_posix(), timeout=13.5
                ),
                label="cpu-contract",
                output_root=output_root.relative_to(project_tmp).as_posix(),
            )
        )
    manifest = json.loads(
        (output_root / "cpu-contract/run-manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["seed"] == parameters.seed == 73
    assert manifest["status"] == "failed" and manifest["failure_code"] == "RuntimeError"


def test_profile_refuses_stale_or_modified_dev_derivation(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner, "ROOT", project_tmp)
    base = yaml.safe_load(
        (Path(__file__).parents[2] / "configs/dev.yaml").read_text(encoding="utf-8")
    )
    base_path = project_tmp / "configs/dev.yaml"
    base_path.parent.mkdir(parents=True)
    base_path.write_text(yaml.safe_dump(base), encoding="utf-8")
    output = project_tmp / "runs/wp13-planner"
    profile = runner.profile_payload(base, seed=73, label="cpu", output_root=output)
    runner._verify_fresh_profile(
        profile, label="cpu", output_root=output, base_path="configs/dev.yaml"
    )
    profile["vision"]["sampling_temperature"] = 0.7
    with pytest.raises(runner.RunnerError, match="fresh selected-base"):
        runner._verify_fresh_profile(
            profile, label="cpu", output_root=output, base_path="configs/dev.yaml"
        )


def test_record_keeps_exact_segments_dependencies_and_one_repair() -> None:
    case = {"id": "case", "format": "natural_language", "prompt": "Two cups."}
    _invocation, segments = runner._invocation(case, runner.RunPlan.model_validate(plan_document()))
    requirement = SimpleNamespace(
        id="r1",
        kind=SimpleNamespace(value="count"),
        depends_on=(),
        binding_evidence=None,
        requested_edit=False,
        source=SimpleNamespace(start=0, end=8, excerpt="Two cups"),
    )

    def attempt(name: str) -> SimpleNamespace:
        return SimpleNamespace(model_dump=lambda **_kwargs: {"attempt": name})

    ledger = SimpleNamespace(
        status=SimpleNamespace(value="complete"),
        planner_payload_version=None,
        requirements=[requirement],
        diagnostics=[],
        planner_attempts=[attempt("normal"), attempt("repair")],
    )
    row = runner._record(case, ledger, segments, 4, 2)
    assert row["repair_used"] is True
    assert row["requirements"] == [
        {
            "id": "r1",
            "kind": "count",
            "excerpt": "Two cups",
            "segment_index": 0,
            "start": 0,
            "end": 8,
            "depends_on": [],
        }
    ]
    # F-REMOVAL: the flag is recorded only when the planner set it.
    requirement.requested_edit = True
    assert runner._record(case, ledger, segments, 4, 2)["requirements"][0]["requested_edit"] is True
    ledger.planner_attempts.append(attempt("repair"))
    with pytest.raises(runner.RunnerError, match="configured attempt"):
        runner._record(case, ledger, segments, 4, 2)


def test_heldout_sha_refusal(project_tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner, "ROOT", project_tmp)
    path = project_tmp / runner.HELDOUT_NAME
    path.write_text('{"schema":"planner-gold-wp13-v2","cases":[{}]}', encoding="utf-8")
    with pytest.raises(runner.RunnerError, match="SHA-256 changed"):
        runner._cases(path, schema="planner-gold-wp13-v2", max_bytes=1048576)


def test_live_confirmation_and_failed_plan_cleanup() -> None:
    with pytest.raises(runner.RunnerError, match="--confirm-live"):
        runner.command_run(argparse.Namespace(confirm_live=False))
    state = {"closed": False}

    class FailingRuntime:
        def __init__(self) -> None:
            self.planner = SimpleNamespace(plan=self.plan)

        async def plan(self, _invocation: Any) -> None:
            raise ValueError("synthetic planner failure")

        async def __aenter__(self) -> FailingRuntime:
            return self

        async def __aexit__(self, *_args: Any) -> None:
            state["closed"] = True

    with pytest.raises(ValueError, match="synthetic planner failure"):
        asyncio.run(runner._plan(FailingRuntime(), "cpu-test-double", 1))
    assert state["closed"]


@pytest.mark.parametrize(
    ("scenario", "tolerance"),
    [
        ("success", 0),
        ("within_tolerance", 7),
        ("preflight_failure", 64),
        ("memory_leak", 7),
        ("after_probe_failure", 64),
        ("unexpected_no_qwen", 64),
    ],
)
def test_run_writes_scorer_record_and_closes_owned_runtime(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, scenario: str, tolerance: int
) -> None:
    monkeypatch.setattr(runner, "ROOT", project_tmp)
    config = project_tmp / "configs/evaluation/wp13-cpu.local.yaml"
    config.parent.mkdir(parents=True)
    config.write_text(
        yaml.safe_dump(
            {
                "requirement_planner": {
                    "provider": "qwen-requirement-planner",
                    "gemini_fallback": {"enabled": False},
                },
                "vlm": {"roles": {"planner": "qwen-requirement-planner"}},
                "vlm_diagnostic": {"enabled": False},
                "vision": {"deployment_mode": "managed_local", "runtime": "llama_cpp"},
            }
        ),
        encoding="utf-8",
    )
    cases = project_tmp / "tests/fixtures/planner_tuning_wp13.json"
    cases.parent.mkdir(parents=True)
    cases.write_text(
        json.dumps(
            {
                "schema": "planner-gold-wp13-v2",
                "cases": [
                    {"id": "cpu", "prompt": "Cup.", "format": "natural_language", "gold": []}
                ],
            }
        ),
        encoding="utf-8",
    )
    (project_tmp / "runs").mkdir()
    planner_source = project_tmp / "src/image_correction/requirement_planner.py"
    planner_source.parent.mkdir(parents=True)
    planner_source.write_text("source", encoding="utf-8")
    vision = SimpleNamespace(
        deployment_mode="managed_local",
        runtime="llama_cpp",
        model_alias="qwen35-2b",
        gguf_sha256="a" * 64,
        mmproj_sha256="b" * 64,
        runtime_release="test",
        runtime_revision="test",
        request_parameters=lambda _stage: SimpleNamespace(thinking=False, seed=73),
    )
    planner = SimpleNamespace(
        gemini_fallback=SimpleNamespace(enabled=False),
        request_timeout_seconds=30,
        max_atomic_excerpt_units=4,
    )
    settings = SimpleNamespace(
        require_vision=lambda: vision,
        requirement_planner=planner,
        vlm_diagnostic=None,
        claude=None,
        verification=SimpleNamespace(provider_id="local", model_id="qwen35-2b"),
        count_verification=None,
        merged_vlm=None,
        placement_planning=None,
        generation_pipeline=None,
    )
    monkeypatch.setattr(
        runner, "load_runtime_settings", lambda *_args: SimpleNamespace(settings=settings)
    )
    before = {"status": "ok", "rows": ["0, CPU test double, 100 MiB, 8192 MiB"]}
    after = {"status": "ok", "rows": ["0, CPU test double, 100 MiB, 8192 MiB"]}
    if scenario == "preflight_failure":
        before = {"status": "unavailable", "error": "CPU_test_double_probe_failure"}
    if scenario in {"within_tolerance", "memory_leak"}:
        after["rows"] = [
            f"0, CPU test double, {107 if scenario == 'within_tolerance' else 108} MiB, 8192 MiB"
        ]
    if scenario == "after_probe_failure":
        after = {"status": "unavailable", "error": "CPU_test_double_probe_failure"}
    snapshots = iter([before, after])
    monkeypatch.setattr(runner, "_gpu_snapshot", lambda _timeout: next(snapshots))
    monkeypatch.setattr(runner, "_verify_fresh_profile", lambda *_args, **_kwargs: None)
    runtime_state = {"closed": False, "created": False}

    class FakeRuntime:
        def __init__(self) -> None:
            runtime_state["created"] = True
            self.planner = SimpleNamespace(plan=self.plan)

        async def plan(self, _invocation: Any) -> Any:
            return SimpleNamespace(ledger="fake", fallback_used=False)

        async def __aenter__(self) -> FakeRuntime:
            return self

        async def __aexit__(self, *_args: Any) -> None:
            self.close()

        def close(self) -> None:
            runtime_state["closed"] = True

    monkeypatch.setattr(
        runner, "requirement_audit_runtime_from_settings", lambda _settings: FakeRuntime()
    )
    monkeypatch.setattr(runner, "_invocation", lambda _case, _plan: ("fake-invocation", ()))
    monkeypatch.setattr(
        runner,
        "_record",
        lambda case, _ledger, _segments, limit, _max_attempts: {
            "id": case["id"],
            "ledger_status": "complete",
            "issue_codes": [],
            "repair_used": False,
            "max_atomic_excerpt_units": limit,
            "requirements": [],
            "evaluation_path": "qwen_path",
            "path_check": "unexpected_no_qwen"
            if scenario == "unexpected_no_qwen"
            else "qwen_called",
            "qwen_call_count": 0 if scenario == "unexpected_no_qwen" else 1,
        },
    )
    args = argparse.Namespace(
        config="configs/evaluation/wp13-cpu.local.yaml",
        cases="tests/fixtures/planner_tuning_wp13.json",
        run_plan=write_run_plan(project_tmp, "tests/fixtures/planner_tuning_wp13.json"),
        label="cpu",
        output_root="runs",
        confirm_live=True,
        preflight_profile=DOUBLE_PROFILE,
        gpu_memory_tolerance_mib=tolerance,
    )
    # Treat the synthetic fixture as the frozen artifact for this CPU-only invocation.
    monkeypatch.setattr(runner, "HELDOUT_SHA256", runner._sha(cases.read_bytes()))
    expected_error = {
        "preflight_failure": "GPU evidence is unavailable",
        "memory_leak": "return to baseline",
        "after_probe_failure": "return to baseline",
        "unexpected_no_qwen": "without a Qwen call",
    }.get(scenario)
    if expected_error:
        with pytest.raises(runner.RunnerError, match=expected_error):
            runner.command_run(args)
    else:
        assert runner.command_run(args) == 0
    assert runtime_state["created"] == runtime_state["closed"] == (scenario != "preflight_failure")
    output = project_tmp / "runs/cpu/planner-run-wp13-v1.json"
    rows = json.loads(output.read_text(encoding="utf-8"))["cases"]
    assert len(rows) == (0 if scenario == "preflight_failure" else 1)
    manifest = json.loads((project_tmp / "runs/cpu/run-manifest.json").read_text(encoding="utf-8"))
    assert manifest["gpu_before"] == before and manifest["gpu_after"] == after
    assert manifest["gpu_memory_tolerance_mib"] == tolerance
    # Decision 412: the manifest stamps the arm it ran (here a profile without the arm).
    assert manifest["vlm_arm"]["arm"] == "default_route"
    assert manifest["status"] == ("failed" if expected_error else "passed")
    with pytest.raises(runner.RunnerError, match="already exists"):
        runner.command_run(args)
    # Success and all failure paths consume the revision across output roots and labels.
    registry = json.loads((project_tmp / runner.HELDOUT_REGISTRY).read_text(encoding="utf-8"))
    assert registry[runner.PLANNER_PROMPT_REVISION][runner.HELDOUT_SHA256]["output"] == "runs/cpu"
    args.label = "retry"
    args.output_root = "runs/another-root"
    args.config = "configs/evaluation/wp13-retry.local.yaml"
    (project_tmp / args.config).write_bytes(config.read_bytes())
    monkeypatch.setattr(runner, "_cases", lambda _path, **_kwargs: ([{"id": "cpu"}], True))
    with pytest.raises(runner.RunnerError, match="already invoked"):
        runner.command_run(args)


def test_registry_atomic_replace_and_revision_keys(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner, "ROOT", project_tmp)
    output = project_tmp / "runs/first"
    runner._reserve_heldout(runner.HELDOUT_SHA256, output)
    registry = project_tmp / runner.HELDOUT_REGISTRY
    initial = registry.read_bytes()
    monkeypatch.setattr(runner, "PLANNER_PROMPT_REVISION", "another-revision")
    replace = runner.os.replace

    def fail_replace(source: Path, target: Path) -> None:
        assert target == registry and source.parent == registry.parent
        assert registry.read_bytes() == initial
        assert "another-revision" in json.loads(source.read_text(encoding="utf-8"))
        raise OSError("synthetic replace failure")

    monkeypatch.setattr(runner.os, "replace", fail_replace)
    with pytest.raises(OSError, match="synthetic replace failure"):
        runner._reserve_heldout(runner.HELDOUT_SHA256, output)
    assert registry.read_bytes() == initial
    # Leftover staging fails closed; only test-owned recovery removes it here.
    with pytest.raises(FileExistsError):
        runner._reserve_heldout(runner.HELDOUT_SHA256, output)
    registry.with_suffix(".json.tmp").unlink()
    monkeypatch.setattr(runner.os, "replace", replace)
    runner._reserve_heldout(runner.HELDOUT_SHA256, output)
    assert len(json.loads(registry.read_text(encoding="utf-8"))) == 2


def test_registry_lock_and_invalid_path_refusal(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner, "ROOT", project_tmp)
    lock = project_tmp / (runner.HELDOUT_REGISTRY + ".lock")
    lock.parent.mkdir(parents=True)
    lock.touch()
    with pytest.raises(runner.RunnerError, match="registry locked"):
        runner._reserve_heldout(runner.HELDOUT_SHA256, project_tmp / "runs/second")
    assert lock.exists()
    monkeypatch.setattr(runner, "HELDOUT_REGISTRY", "../outside/registry.json")
    with pytest.raises(runner.RunnerError, match="outside project"):
        runner._reserve_heldout(runner.HELDOUT_SHA256, project_tmp / "runs/second")


def test_changed_heldout_refused_before_config_or_gpu(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner, "ROOT", project_tmp)
    path = project_tmp / "tests/fixtures" / runner.HELDOUT_NAME
    path.parent.mkdir(parents=True)
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(runner.RunnerError, match="SHA-256 changed"):
        runner.command_run(
            argparse.Namespace(
                confirm_live=True,
                preflight_profile=DOUBLE_PROFILE,
                gpu_memory_tolerance_mib=0,
                label="changed",
                config="configs/evaluation/wp13-changed.local.yaml",
                cases=path.relative_to(project_tmp).as_posix(),
                run_plan=write_run_plan(project_tmp, path.relative_to(project_tmp).as_posix()),
                output_root="runs/changed",
            )
        )
    assert not (project_tmp / runner.HELDOUT_REGISTRY).exists()


@pytest.mark.parametrize(
    "failure",
    [
        FileNotFoundError(),
        runner.subprocess.TimeoutExpired("test-double", 5),
        runner.subprocess.CalledProcessError(1, "test-double"),
    ],
)
def test_nvidia_smi_failure_test_double(
    monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    def fail(*_args: Any, **_kwargs: Any) -> Any:
        raise failure

    monkeypatch.setattr(runner.subprocess, "run", fail)
    snapshot = runner._gpu_snapshot(5.0)
    assert snapshot["status"] == "unavailable"
    with pytest.raises(runner.RunnerError, match="unavailable"):
        runner._gpu_memory(snapshot)


@pytest.mark.parametrize(
    "rows",
    [
        [],
        ["0, test, N/A, 8192 MiB"],
        ["0, test, -1 MiB, 8192 MiB"],
        ["0, test, 1 MiB, 8192 MiB"] * 2,
    ],
)
def test_malformed_gpu_reading_test_double(rows: list[str]) -> None:
    with pytest.raises(runner.RunnerError, match="GPU evidence"):
        runner._gpu_memory({"status": "ok", "rows": rows})


def test_gpu_cleanup_checks_all_devices_test_double() -> None:
    before = {"status": "ok", "rows": ["0, test, 100 MiB, 8192 MiB", "1, test, 100 MiB, 8192 MiB"]}
    after = {"status": "ok", "rows": ["0, test, 80 MiB, 8192 MiB", "1, test, 108 MiB, 8192 MiB"]}
    assert runner._gpu_cleanup(before, after, 7)["status"] == "failed"
    assert runner._gpu_cleanup(before, after, 8)["status"] == "passed"
    after["rows"].pop()
    with pytest.raises(runner.RunnerError, match="topology"):
        runner._gpu_cleanup(before, after, 8)


@pytest.mark.parametrize("value", [-1, True, 1.5])
def test_invalid_gpu_tolerance_refused_before_any_work(value: Any) -> None:
    with pytest.raises(runner.RunnerError, match="nonnegative integer"):
        runner.command_run(argparse.Namespace(confirm_live=True, gpu_memory_tolerance_mib=value))


def test_fixture_path_metadata_matches_real_structured_prepass() -> None:
    from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
    from image_correction.requirement_ledger import build_structured_requirement_ledger

    deterministic = []
    for filename in (runner.HELDOUT_NAME, "planner_tuning_wp13.json"):
        cases, _heldout = runner._cases(
            runner.ROOT / "tests/fixtures" / filename,
            schema="planner-gold-wp13-v2",
            max_bytes=1048576,
        )
        for case in cases:
            original = build_prompt_envelope(
                prompt_id=case["id"],
                role=PromptRole.ORIGINAL,
                raw_content=case["prompt"],
                declared_format=PromptFormat(case["format"]),
            )
            ledger = build_structured_requirement_ledger(original, max_atomic_excerpt_units=4)
            row = runner._record(case, ledger, runner.segment_prompt(original), 4, 2)
            if ledger.status.value == "complete":
                deterministic.append(case["id"])
                assert row["complete_without_qwen"] and row["qwen_call_count"] == 0
                assert row["path_check"] == "expected_deterministic"
                unmarked = {key: value for key, value in case.items() if key != "evaluation_path"}
                assert (
                    runner._record(unmarked, ledger, runner.segment_prompt(original), 4, 2)[
                        "path_check"
                    ]
                    == "unexpected_no_qwen"
                )
    assert deterministic == ["tags-portrait", "json-nested-escaped"]

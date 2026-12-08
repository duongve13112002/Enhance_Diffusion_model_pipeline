"""CPU tests of ``scripts/wp8_editor_comparison.py``, the WP8 command protocol (R2 P7).

The script is loaded from this checkout by path. Command tests run against a
project-local copy of ``configs/`` and ``prompts/`` (the ``wp8_root`` fixture) with the
two evidence checker scripts copied beside it; only the import-origin check is replaced
there, by a labelled test double, because the copy has no ``src/``. The origin check
itself is tested unpatched. No model, provider, GPU, network or owned service runs here:
every live command is refused before it reaches one, and nothing here is live evidence.
"""

from __future__ import annotations

import dataclasses
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from test_wp8_evaluation import (  # noqa: F401  (wp8_root fixture import)
    NOW,
    QWEN_ROUTE,
    SDXL,
    SETTINGS_PATH,
    include_qwen,
    prepare,
    wp8_root,
    write_qwen_profile,
    write_settings,
)
from test_wp8_report import candidate, import_doc, score_doc

from image_correction import correction_production
from image_correction.config import load_runtime_settings
from image_correction.wp8_contracts import QWEN_REQUALIFICATION_FAILED, canonical_json
from image_correction.wp8_evaluation import WP8EvaluationError
from image_correction.wp8_live import load_live_inputs
from image_correction.wp8_live_process import production_route_facts
from image_correction.wp8_live_runtime import (
    BASELINE_IMPORT_SCHEMA,
    baseline_identity,
    load_baseline,
)
from tests.unit.gpu_preflight_support import DOUBLE_PROFILE, preflight_gate_passes

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "wp8_editor_comparison.py"
SIBLINGS = ("verify_evidence_bindings", "check_evidence_composition")
ARTIFACT_URL = "https://claude.ai/artifact/wp8-test-0001"


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location("wp8_editor_comparison_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    for name in SIBLINGS:
        # The script registers each sibling checker it loads; the test restores sys.modules.
        monkeypatch.setitem(sys.modules, f"wp8_evidence_{name}", ModuleType("placeholder"))
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def checkout(
    wp8_root: Path,  # noqa: F811
    script: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> Path:
    """The copied project as its own checkout, with the real sibling checker scripts."""

    # Labelled test double: the copy has no src/, so the origin binding of
    # image_correction to the checkout is not checked here (tested unpatched below).
    monkeypatch.setattr(script, "require_checkout_source", lambda checkout: None)
    (wp8_root / "scripts").mkdir()
    for name in SIBLINGS:
        shutil.copyfile(ROOT / "scripts" / f"{name}.py", wp8_root / "scripts" / f"{name}.py")
    return wp8_root


def cli(
    script: ModuleType,
    capsys: pytest.CaptureFixture[str],
    *argv: str,
    checkout: Path,
) -> tuple[int, dict[str, Any]]:
    """Run one command and return its exit code and its single canonical JSON line."""

    code = script.main(list(argv), checkout=checkout)
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1, lines
    payload = json.loads(lines[0])
    assert canonical_json(payload).decode("utf-8").rstrip("\n") == lines[0]
    return code, payload


def on_run(command: str, root: Path, run_root: str, *extra: str) -> tuple[str, ...]:
    return (command, "--project-root", str(root), "--run-root", run_root, *extra)


@pytest.mark.parametrize(
    ("argv", "command", "message"),
    [
        ((), None, "required"),
        (("unknown",), None, "invalid choice"),
        (("seal",), None, "--project-root"),
        (("seal", "--project-root", "."), None, "--run-root"),
        (
            ("run-phase", "--project-root", ".", "--run-root", "r", "--phase", "bogus"),
            None,
            "invalid choice",
        ),
        (
            (
                "run-phase",
                "--project-root",
                ".",
                "--run-root",
                "r",
                "--phase",
                "plan",
                "--preflight-profile",
                DOUBLE_PROFILE,
            ),
            "run-phase",
            "--confirm-live",
        ),
        (
            ("record-delivery", "--project-root", ".", "--run-root", "r", "--version", "v001"),
            None,
            "--artifact-url",
        ),
    ],
    ids=[
        "no-command",
        "unknown-command",
        "missing-root",
        "missing-run-root",
        "unknown-phase",
        "live-unconfirmed",
        "missing-url",
    ],
)
def test_usage_errors_keep_the_json_protocol(
    script: ModuleType,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    argv: tuple[str, ...],
    command: str | None,
    message: str,
) -> None:
    monkeypatch.chdir(ROOT)
    code, payload = cli(script, capsys, *argv, checkout=ROOT)
    assert code == script.EXIT_USAGE == 2
    assert payload["status"] == "usage_error" and payload["command"] == command
    assert message in payload["error"]


def test_project_root_must_be_this_checkout(
    script: ModuleType,
    capsys: pytest.CaptureFixture[str],
    wp8_root: Path,  # noqa: F811
) -> None:
    code, payload = cli(script, capsys, *on_run("validate", wp8_root, "runs/x"), checkout=ROOT)
    assert (code, payload["status"], payload["command"]) == (2, "usage_error", "validate")
    assert payload["error"] == "--project-root must be this checkout"


def test_origin_check_refuses_an_image_correction_of_another_checkout(
    script: ModuleType,
    capsys: pytest.CaptureFixture[str],
    wp8_root: Path,  # noqa: F811
) -> None:
    script.require_checkout_source(ROOT)
    with pytest.raises(script.UsageError, match="image_correction is imported from"):
        script.require_checkout_source(wp8_root)
    code, payload = cli(script, capsys, *on_run("validate", wp8_root, "runs/x"), checkout=wp8_root)
    assert (code, payload["status"]) == (2, "usage_error")
    assert "image_correction is imported from" in payload["error"]


def test_child_process_keeps_the_protocol_and_the_checkout_binding(
    wp8_root: Path,  # noqa: F811
) -> None:
    scratch = wp8_root / ".tmp"
    scratch.mkdir()
    environment = os.environ.copy()
    environment.update(
        PYTHONPATH=str(ROOT / "src"),
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
        TMP=str(scratch),
        TEMP=str(scratch),
        TMPDIR=str(scratch),
    )
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), *on_run("validate", wp8_root, "runs/x")],
        cwd=wp8_root,
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert completed.returncode == 2, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload == {
        "command": "validate",
        "error": "--project-root must be this checkout",
        "status": "usage_error",
    }


def test_prepare_verifies_fixture_bytes_and_creates_nothing_on_refusal(
    script: ModuleType,
    checkout: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, payload = cli(
        script,
        capsys,
        "prepare",
        "--project-root",
        str(checkout),
        "--evaluation-profile",
        SETTINGS_PATH,
        "--run-id",
        "c1",
        checkout=checkout,
    )
    assert (code, payload["status"], payload["command"]) == (1, "refused", "prepare")
    assert payload["error_type"] == "WP8EvaluationError"
    assert payload["error"] == "Sprint 4 fixture is invalid or its bytes differ"
    assert not (checkout / "runs").exists()
    for name in SIBLINGS:
        # The real checker scripts were loaded from this checkout, by path.
        loaded = sys.modules[f"wp8_evidence_{name}"]
        assert Path(str(loaded.__file__)).resolve() == (checkout / "scripts" / f"{name}.py")


def test_live_commands_refuse_an_unverified_freeze_before_any_service(
    script: ModuleType,
    checkout: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    preflight_gate_passes(monkeypatch, script)
    run = prepare(checkout)
    run_root = run.run_root_relative
    (checkout / "runs" / "baseline.json").write_bytes(b"{}")
    refusals = [
        (
            on_run(
                "run-phase",
                checkout,
                run_root,
                "--phase",
                "plan",
                "--confirm-live",
                "--preflight-profile",
                DOUBLE_PROFILE,
            ),
            "fixture",
        ),
        (on_run("ground", checkout, run_root), "fixture"),
        (
            on_run("import-baseline", checkout, run_root, "--baseline-file", "runs/baseline.json"),
            "fixture",
        ),
        (
            on_run("import-baseline", checkout, run_root, "--baseline-file", SETTINGS_PATH),
            "outside its directory",
        ),
        (on_run("validate", checkout, run_root), "manifest"),
        (on_run("select-pm-sample", checkout, run_root), "seal the run"),
        (on_run("report", checkout, run_root), "seal the run"),
        (on_run("validate", checkout, "runs/r2-editor-comparison/absent"), ""),
    ]
    for argv, message in refusals:
        code, payload = cli(script, capsys, *argv, checkout=checkout)
        assert (code, payload["status"], payload["command"]) == (1, "refused", argv[0]), payload
        assert message in payload["error"], payload
    # No live phase reached production_context: no log directory, no owned service.
    assert not (checkout / run.settings.paths.scratch_root_for(run.run_id)).exists()


def test_defer_mode_flow_imports_scores_seals_reports_and_records_delivery(
    script: ModuleType,
    checkout: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    run = prepare(checkout)
    run_root = run.run_root_relative
    row = candidate(run, "C03", SDXL, decision=True)
    scores = [score_doc(run, row, role, severity=1) for role in ("raw", "final")]
    (checkout / "runs" / "scores.json").write_bytes(import_doc(run, scores))

    def ok(*argv: str) -> Mapping[str, Any]:
        code, payload = cli(
            script, capsys, *on_run(argv[0], checkout, run_root, *argv[1:]), checkout=checkout
        )
        assert (code, payload["status"], payload["command"]) == (0, "ok", argv[0]), payload
        result = payload["result"]
        assert isinstance(result, dict)
        return result

    def refused(message: str, *argv: str) -> None:
        code, payload = cli(
            script, capsys, *on_run(argv[0], checkout, run_root, *argv[1:]), checkout=checkout
        )
        assert (code, payload["status"], payload["command"]) == (1, "refused", argv[0]), payload
        assert message in payload["error"], payload

    refused("outside its directory", "import-scores", "--score-file", SETTINGS_PATH)
    assert ok("import-scores", "--score-file", "runs/scores.json") == {
        "scores": 2,
        "adjudications": 0,
    }
    refused("already recorded", "import-scores", "--score-file", "runs/scores.json")

    def bound(result: Mapping[str, Any], name: str, expected: str) -> None:
        # Every written record is reported by its project-relative path and digest.
        assert result[name] == f"{run_root}/{expected}"
        data = (checkout / str(result[name])).read_bytes()
        assert hashlib.sha256(data).hexdigest() == result["sha256"]

    bound(ok("select-dilation"), "dilation_selection", "dilation-selection.json")
    refused("decision-131 include-mode step", "seal-families")
    refused("decision-131 include-mode step", "admit-qwen")
    sealed = ok("seal")
    bound(sealed, "manifest", run.settings.paths.manifest_name)
    refused("already sealed", "seal")
    validation = ok("validate")
    assert validation["status"] == "valid"
    assert validation["manifest_sha256"] == sealed["sha256"]
    bound(ok("select-pm-sample"), "pm_sample", "pm-sample.json")
    report = ok("report")
    assert report["report_version"] == "v001" and report["delivery_label"] == "two_editor"
    assert report["gallery_complete"] is False
    assert (checkout / str(report["gallery"])).is_file()
    refused(
        "private claude.ai artifact",
        "record-delivery",
        "--version",
        "v001",
        "--artifact-url",
        "http://claude.ai/artifact/x",
    )
    refused("look like v001", "record-delivery", "--version", "1", "--artifact-url", ARTIFACT_URL)
    delivery = ok("record-delivery", "--version", "v001", "--artifact-url", ARTIFACT_URL)
    bound(delivery, "delivery_receipt", "reports/v001/delivery-receipt.json")
    refused(
        "already exists", "record-delivery", "--version", "v001", "--artifact-url", ARTIFACT_URL
    )
    assert ok("report")["report_version"] == "v002"


def test_admit_qwen_runs_the_real_evidence_checkers_and_records_a_refusal(
    script: ModuleType,
    checkout: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write_settings(checkout, include_qwen)
    write_qwen_profile(checkout)
    run = prepare(checkout)
    run_root = run.run_root_relative
    code, payload = cli(
        script, capsys, *on_run("admit-qwen", checkout, run_root), checkout=checkout
    )
    assert (code, payload["status"]) == (1, "refused")
    assert "follows the SDXL/FLUX family seal" in payload["error"]
    code, payload = cli(
        script, capsys, *on_run("seal-families", checkout, run_root), checkout=checkout
    )
    assert (code, payload["status"]) == (0, "ok")
    seal = payload["result"]
    assert seal["family_seal"] == f"{run_root}/family-seal.json"
    data = (checkout / seal["family_seal"]).read_bytes()
    assert hashlib.sha256(data).hexdigest() == seal["sha256"]
    code, payload = cli(
        script, capsys, *on_run("admit-qwen", checkout, run_root), checkout=checkout
    )
    # The copied project holds none of the Qwen route's bound evidence, so the real
    # binding/composition gate refuses the phase; the refusal is a recorded result.
    assert code == 0 and payload["status"] == "ok"
    result = payload["result"]
    assert (result["status"], result["reason_code"]) == ("refused", QWEN_REQUALIFICATION_FAILED)
    profile = f"configs/evaluation/wp8-t1-{QWEN_ROUTE}-plan.local.yaml"
    assert str(result["detail"]).startswith(
        f"WP8EvaluationError: evidence bindings of {profile} fail: MISSING"
    )


class _Binding:
    def __init__(self, text: str, *, failed: bool) -> None:
        self.text = text
        self.failed = failed

    def line(self) -> str:
        return self.text


def _bindings(*items: _Binding, error: Exception | None = None) -> ModuleType:
    def check_profile(root: Path, profile: str) -> list[_Binding]:
        if error is not None:
            raise error
        return list(items)

    return SimpleNamespace(check_profile=check_profile)  # type: ignore[return-value]


def _composition(
    lines: tuple[str, ...], failures: int, *, error: Exception | None = None
) -> ModuleType:
    def check_profile(root: Path, profile: str, *, emit: Callable[[str], None]) -> int:
        for line in lines:
            emit(line)
        if error is not None:
            raise error
        return failures

    return SimpleNamespace(check_profile=check_profile)  # type: ignore[return-value]


GOOD = _Binding("OK .editor.routes[0].http_evidence_path", failed=False)


@pytest.mark.parametrize(
    ("bindings", "composition", "message"),
    [
        (
            _bindings(GOOD, _Binding("MISSING .a", failed=True)),
            _composition((), 0),
            "evidence bindings of p.yaml fail: MISSING .a",
        ),
        (
            _bindings(error=ValueError("bad yaml")),
            _composition((), 0),
            "evidence bindings of p.yaml are unreadable: bad yaml",
        ),
        (
            _bindings(error=OSError("denied")),
            _composition((), 0),
            "evidence bindings of p.yaml are unreadable: denied",
        ),
        (
            _bindings(GOOD),
            _composition(("route a OK bound", "route b FAIL stale"), 1),
            "evidence composition of p.yaml fails: route b FAIL stale",
        ),
        (
            _bindings(GOOD),
            _composition((), 0, error=KeyError("secret-free")),
            "evidence composition of p.yaml failed: KeyError",
        ),
    ],
    ids=["failed-binding", "unreadable-yaml", "unreadable-os", "composition-fail", "raises"],
)
def test_evidence_checker_refuses_every_failure_class(
    script: ModuleType,
    bindings: ModuleType,
    composition: ModuleType,
    message: str,
) -> None:
    checker = script.evidence_checker(ROOT, bindings=bindings, composition=composition)
    with pytest.raises(WP8EvaluationError) as raised:
        checker("p.yaml")
    assert str(raised.value) == message


def test_evidence_checker_returns_the_lines_and_bounds_refusal_detail(script: ModuleType) -> None:
    checker = script.evidence_checker(
        ROOT, bindings=_bindings(GOOD), composition=_composition(("route a OK bound",), 0)
    )
    assert checker("p.yaml") == {
        "bindings": ["OK .editor.routes[0].http_evidence_path"],
        "composition": ["route a OK bound"],
    }
    long = _Binding("MISSING ." + "x" * 5_000, failed=True)
    checker = script.evidence_checker(
        ROOT, bindings=_bindings(long, long), composition=_composition((), 0)
    )
    with pytest.raises(WP8EvaluationError) as raised:
        checker("p.yaml")
    prefix = "evidence bindings of p.yaml fail: "
    assert str(raised.value).startswith(prefix + "MISSING .xxx")
    assert len(str(raised.value)) == len(prefix) + script.MAX_EVIDENCE_DETAIL_CHARACTERS


def test_sibling_loader_loads_the_real_checkers_and_refuses_a_missing_one(
    script: ModuleType,
    wp8_root: Path,  # noqa: F811
) -> None:
    for name in SIBLINGS:
        module = script._load_sibling(ROOT, name)
        assert callable(module.check_profile)
        assert Path(str(module.__file__)).resolve() == (ROOT / "scripts" / f"{name}.py")
    with pytest.raises(script.UsageError, match="verify_evidence_bindings is missing"):
        script._load_sibling(wp8_root, "verify_evidence_bindings")


def test_non_default_scratch_root_places_the_logs(
    script: ModuleType,
    wp8_root: Path,  # noqa: F811
) -> None:
    def moved(raw: dict[str, Any]) -> None:
        raw["paths"]["scratch_root"] = ".tmp/wp8-alternate-{run_id}"

    write_settings(wp8_root, moved)
    run = prepare(wp8_root)
    logs = script._logs_directory(run, "plan", NOW)
    assert logs == (wp8_root / ".tmp/wp8-alternate-t1/logs/plan-20261003T120000000000Z").resolve()
    assert not (wp8_root / ".tmp/wp8-t1").exists()


def test_log_directory_is_create_only_and_inside_the_project_tmp(
    script: ModuleType,
    wp8_root: Path,  # noqa: F811
) -> None:
    run = prepare(wp8_root)
    first = script._logs_directory(run, "plan", NOW)
    scratch = wp8_root / run.settings.paths.scratch_root_for(run.run_id)
    assert first == (scratch / "logs" / "plan-20261003T120000000000Z").resolve()
    assert first.is_dir()
    with pytest.raises(WP8EvaluationError, match="already exists"):
        script._logs_directory(run, "plan", NOW)
    # model_copy skips the contract validator, which already refuses this value.
    paths = run.settings.paths.model_copy(update={"scratch_root": "runs/wp8-{run_id}"})
    settings = run.settings.model_copy(update={"paths": paths})
    outside = dataclasses.replace(run, settings=settings)
    with pytest.raises(WP8EvaluationError, match=r"outside the project \.tmp"):
        script._logs_directory(outside, "plan", NOW)


def _write_baseline_import(root: Path, run: Any) -> tuple[bytes, str, str]:
    profile = run.profile(f"{SDXL}-plan")
    facts = production_route_facts(
        load_runtime_settings(profile.relative_path, root),
        run.settings.route(SDXL),
    )
    baseline_id, identity = baseline_identity(SDXL, facts.baseline_components)
    source = {
        "schema_version": "r2-wp8-step-baseline-v1",
        "run_id": "test-calibration",
        "baseline_id": baseline_id,
        "identity_sha256": identity,
        "route_id": SDXL,
        "status": "frozen",
        "source": "calibration",
        "reason_code": None,
        "row_slug": "test-row",
        "job_id": "test-job",
        "telemetry_generation": 1,
        "import_sha256": None,
        "source_report_path": None,
        "source_report_sha256": None,
        "created_at": NOW.isoformat(),
        "first_step_seconds": 1.0,
        "max_step_seconds": 0.5,
        "tail_seconds": 0.8,
        "total_steps": 4,
    }
    stored = run.store.create_json("test-calibration.json", source)
    data = json.dumps(
        {
            "schema_version": BASELINE_IMPORT_SCHEMA,
            "run_id": run.run_id,
            "profile_id": profile.profile_id,
            "identity_sha256": identity,
            "source_report_path": run.store.project_relative(stored.relative_path),
            "source_report_sha256": stored.sha256,
        }
    ).encode()
    (root / "runs" / "baseline.json").write_bytes(data)
    return data, baseline_id, identity


def test_import_baseline_uses_configured_max_baseline_import_bytes(
    script: ModuleType,
    checkout: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        correction_production,
        "_load_route_capabilities",
        lambda *_args: SimpleNamespace(capability_id="labelled-capability-double"),
    )
    run1 = prepare(checkout, "t1")
    probe_bytes, _, _ = _write_baseline_import(checkout, run1)

    write_settings(
        checkout, lambda raw: raw["limits"].update(max_baseline_import_bytes=len(probe_bytes) - 1)
    )
    run2 = prepare(checkout, "t2")
    short_bytes, _, _ = _write_baseline_import(checkout, run2)
    assert len(short_bytes) == len(probe_bytes)
    code, payload = cli(
        script,
        capsys,
        *on_run(
            "import-baseline",
            checkout,
            run2.run_root_relative,
            "--baseline-file",
            "runs/baseline.json",
        ),
        checkout=checkout,
    )
    assert (code, payload["status"], payload["command"]) == (1, "refused", "import-baseline"), (
        payload
    )
    assert "exceeds its byte bound" in payload["error"], payload

    write_settings(
        checkout, lambda raw: raw["limits"].update(max_baseline_import_bytes=len(probe_bytes))
    )
    run3 = prepare(checkout, "t3")
    exact_bytes, baseline_id, identity = _write_baseline_import(checkout, run3)
    assert len(exact_bytes) == len(probe_bytes)
    real_production_context = script.production_context
    monkeypatch.setattr(
        script,
        "load_live_inputs",
        lambda run, **kw: load_live_inputs(run, require_verified_fixtures=False),
    )
    monkeypatch.setattr(
        script,
        "production_context",
        lambda run, inputs, *, logs: real_production_context(
            dataclasses.replace(run, freeze={**run.freeze, "fixture_bytes_verified": True}),
            inputs,
            logs=logs,
        ),
    )
    code, payload = cli(
        script,
        capsys,
        *on_run(
            "import-baseline",
            checkout,
            run3.run_root_relative,
            "--baseline-file",
            "runs/baseline.json",
        ),
        checkout=checkout,
    )
    assert (code, payload["status"], payload["command"]) == (0, "ok", "import-baseline"), payload
    assert load_baseline(run3, baseline_id, identity).state == "frozen"

from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import image_correction.cli as cli_module
from image_correction.cli import main


def test_doctor_reports_project_environment_without_checking_secret_values(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = main(["doctor", "--project-root", str(project_root), "--config", "configs/dev.yaml"])
    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert result == 0
    assert payload["status"] == "ok"
    assert payload["credential_values_checked"] is False
    assert payload["models_loaded"] is False


def test_service_info_is_truthfully_unconfigured(
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = main(["service-info"])
    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert result == 0
    assert payload["status"] == "not_ready"
    assert payload["models"] == []


def test_qwen_bootstrap_rejects_external_profile_without_loading_credentials(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = main(
        [
            "qwen-bootstrap",
            "--project-root",
            str(project_root),
            "--config",
            "configs/external-qwen.example.yaml",
        ]
    )

    assert result == 2
    assert json.loads(capsys.readouterr().out) == {
        "status": "failed",
        "reason": "artifact_setup",
    }


class FakeBootstrapper:
    def __init__(self, *_args: object, **_kwargs: object) -> None:
        return None

    def ensure(self, manifest: object) -> object:
        return SimpleNamespace(
            manifest_sha256=manifest.sha256,
            downloaded=False,
        )


def test_qwen_bootstrap_verifies_release_profile_without_network(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli_module, "ArtifactBootstrapper", FakeBootstrapper)
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)

    result = main(
        [
            "qwen-bootstrap",
            "--project-root",
            str(project_root),
            "--config",
            "configs/dev.yaml",
        ]
    )
    payload = json.loads(capsys.readouterr().out)

    assert result == 0
    assert payload["status"] == "ok"
    assert payload["runtime"]["mode"] == "release_archive"
    assert payload["credential_mode"] == "anonymous"


def test_qwen_bootstrap_rejects_unapproved_release_manifest(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli_module, "ArtifactBootstrapper", FakeBootstrapper)
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    monkeypatch.setattr(
        cli_module,
        "load_artifact_manifest",
        lambda *_args: SimpleNamespace(sha256="0" * 64),
    )

    result = main(
        [
            "qwen-bootstrap",
            "--project-root",
            str(project_root),
            "--config",
            "configs/dev.yaml",
        ]
    )

    assert result == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "artifact_setup"


def test_qwen_bootstrap_dispatches_linux_source_build(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built = SimpleNamespace(
        reused=False,
        manifest=SimpleNamespace(sha256="a" * 64),
    )

    class FakeBuilder:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            return None

        def build(self) -> object:
            return built

    monkeypatch.setattr(cli_module, "ArtifactBootstrapper", FakeBootstrapper)
    monkeypatch.setattr(cli_module, "LlamaSourceBuilder", FakeBuilder)
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)

    result = main(
        [
            "qwen-bootstrap",
            "--project-root",
            str(project_root),
            "--config",
            "configs/linux-h200.yaml",
            "--download",
            "--build-jobs",
            "4",
            "--cuda-architecture",
            "90",
        ]
    )
    payload = json.loads(capsys.readouterr().out)

    assert result == 0
    assert payload["runtime"]["mode"] == "source_build"
    assert payload["runtime"]["acquired"] is True


def test_live_smoke_commands_report_machine_readable_results(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    monkeypatch.setattr(
        cli_module,
        "run_qwen_image_dependence_smoke",
        lambda *_args, **_kwargs: SimpleNamespace(
            passed=True,
            startup_seconds=1.0,
            inference_seconds=(2.0, 3.0),
            observations=(
                SimpleNamespace(subject="fox"),
                SimpleNamespace(subject="car"),
            ),
            service_stopped=True,
        ),
    )
    result = main(
        [
            "qwen-live-smoke",
            "--project-root",
            str(project_root),
            "--fox-image",
            "runs/fox.png",
            "--car-image",
            "runs/car.png",
            "--output-dir",
            "runs/smoke",
        ]
    )
    assert result == 0
    assert json.loads(capsys.readouterr().out)["subjects"] == ["fox", "car"]

    monkeypatch.setattr(
        cli_module,
        "run_qwen_audit_smoke",
        lambda *_args, **_kwargs: SimpleNamespace(
            passed=True,
            recommendation="unchanged",
            requirement_count=1,
            service_stopped=True,
        ),
    )
    result = main(
        [
            "qwen-audit-smoke",
            "--project-root",
            str(project_root),
            "--source-image",
            "runs/fox.png",
            "--original-prompt",
            "A fox.",
            "--output-dir",
            "runs/audit",
        ]
    )
    assert result == 0
    assert json.loads(capsys.readouterr().out)["recommendation"] == "unchanged"


def test_module_entrypoint_dispatches_cli(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "argv", ["image-correction", "service-info"])
    with pytest.raises(SystemExit) as captured:
        runpy.run_module("image_correction.__main__", run_name="__main__")

    assert captured.value.code == 0
    assert json.loads(capsys.readouterr().out)["status"] == "not_ready"


@pytest.mark.parametrize("config", ["README.md", "../outside.yaml"])
def test_doctor_redacts_invalid_project_or_config_paths(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
    config: str,
) -> None:
    result = main(["doctor", "--project-root", str(project_root), "--config", config])
    captured = capsys.readouterr()

    assert result == 2
    assert json.loads(captured.out) == {
        "status": "failed",
        "reason": "configuration_or_environment",
    }
    assert config not in captured.out


def test_doctor_redacts_missing_project_root(
    project_tmp: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    missing = project_tmp / "private-missing-root"
    result = main(["doctor", "--project-root", str(missing)])
    captured = capsys.readouterr()

    assert result == 2
    assert "private-missing-root" not in captured.out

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


def test_knowledge_serve_uses_configured_runtime_without_opening_a_real_port(
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: list[object] = []
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    monkeypatch.setattr(
        cli_module,
        "serve_curator_service",
        lambda resolved: observed.append(resolved),
    )

    result = main(
        [
            "knowledge-serve",
            "--project-root",
            str(project_root),
            "--config",
            "configs/dev.yaml",
        ]
    )

    assert result == 0
    assert len(observed) == 1


def test_embedding_serve_uses_configured_runtime_without_opening_a_real_port(
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: list[object] = []
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    monkeypatch.setattr(
        cli_module,
        "serve_managed_embedding_service",
        lambda resolved: observed.append(resolved),
    )

    result = main(
        [
            "embedding-serve",
            "--project-root",
            str(project_root),
            "--config",
            "configs/dev.yaml",
        ]
    )

    assert result == 0
    assert len(observed) == 1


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


def test_sam3_bootstrap_rejects_external_profile_without_loading_credentials(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = main(
        [
            "sam3-bootstrap",
            "--project-root",
            str(project_root),
            "--config",
            "configs/external-sam3.example.yaml",
        ]
    )

    assert result == 2
    assert json.loads(capsys.readouterr().out) == {
        "status": "failed",
        "reason": "sam3_artifact_setup",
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


def test_sam3_bootstrap_verifies_snapshot_without_network_or_secret_access(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli_module, "ArtifactBootstrapper", FakeBootstrapper)
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)

    result = main(
        [
            "sam3-bootstrap",
            "--project-root",
            str(project_root),
            "--config",
            "configs/dev.yaml",
        ]
    )
    payload = json.loads(capsys.readouterr().out)

    assert result == 0
    assert payload["status"] == "ok"
    assert payload["sam3"]["acquired"] is False
    assert payload["sam3"]["offline_only_startup"] is True
    assert payload["credential_mode"] == "anonymous"
    assert "sam3" in payload


def test_sam3_bootstrap_rejects_token_use_without_download_before_secret_loading(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)

    class UnexpectedSecretLoader:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            raise AssertionError("secret loader must not be constructed")

    monkeypatch.setattr(cli_module, "SecretLoader", UnexpectedSecretLoader)
    result = main(
        [
            "sam3-bootstrap",
            "--project-root",
            str(project_root),
            "--config",
            "configs/dev.yaml",
            "--use-hf-token",
        ]
    )

    assert result == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "sam3_artifact_setup"


def test_sam3_bootstrap_passes_token_loader_to_double_without_reading_secret(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    constructed: list[object] = []

    class RecordingSecretLoader:
        def __init__(self, paths: object) -> None:
            constructed.append(paths)

        def load(self, _configured_path: object) -> object:
            raise AssertionError("bootstrap double must not read a secret")

    monkeypatch.setattr(cli_module, "ArtifactBootstrapper", FakeBootstrapper)
    monkeypatch.setattr(cli_module, "SecretLoader", RecordingSecretLoader)
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)

    result = main(
        [
            "sam3-bootstrap",
            "--project-root",
            str(project_root),
            "--config",
            "configs/dev.yaml",
            "--download",
            "--use-hf-token",
        ]
    )
    payload = json.loads(capsys.readouterr().out)

    assert result == 0
    assert constructed
    assert payload["credential_mode"] == "token"
    assert payload["secrets_exposed"] is False


def test_sam3_bootstrap_rejects_changed_manifest_pin(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    monkeypatch.setattr(
        cli_module,
        "load_artifact_manifest",
        lambda *_args: SimpleNamespace(
            repository="facebook/sam3",
            revision="3c879f39826c281e95690f02c7821c4de09afae7",
            sha256="0" * 64,
            destination="models/sam3/facebook-sam3-3c879f39826c281e95690f02c7821c4de09afae7",
            files=(SimpleNamespace(filename="model.safetensors"),),
        ),
    )

    result = main(
        [
            "sam3-bootstrap",
            "--project-root",
            str(project_root),
            "--config",
            "configs/dev.yaml",
        ]
    )

    assert result == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "sam3_artifact_setup"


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


def test_sam3_live_smoke_command_is_explicit_and_reports_scheduler_evidence(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    monkeypatch.setattr(
        cli_module,
        "run_sam3_live_smoke",
        lambda *_args, **_kwargs: SimpleNamespace(
            passed=True,
            case_count=7,
            concurrent_overlap_observed=True,
            scheduler=SimpleNamespace(max_batch_size=2, max_active_batches=1),
            service_stopped=True,
        ),
    )

    result = main(
        [
            "sam3-live-smoke",
            "--project-root",
            str(project_root),
            "--fixture-dir",
            "runs/sam3-fixtures",
            "--output-dir",
            "runs/sam3-output",
        ]
    )

    assert result == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["case_count"] == 7
    assert payload["concurrent_overlap_observed"] is True
    assert payload["max_batch_size"] == 2


def test_qwen_concurrency_smoke_command_reports_overlap_evidence(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    monkeypatch.setattr(
        cli_module,
        "run_qwen_concurrency_smoke",
        lambda *_args, **_kwargs: SimpleNamespace(
            passed=True,
            parallel_slots=2,
            overlap_seconds=0.25,
            concurrent_wall_seconds=0.3,
            service_stopped=True,
        ),
    )

    result = main(
        [
            "qwen-concurrency-smoke",
            "--project-root",
            str(project_root),
            "--first-image",
            "runs/first.png",
            "--second-image",
            "runs/second.png",
            "--output-dir",
            "runs/concurrency",
        ]
    )

    assert result == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["parallel_slots"] == 2
    assert payload["overlap_seconds"] == 0.25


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

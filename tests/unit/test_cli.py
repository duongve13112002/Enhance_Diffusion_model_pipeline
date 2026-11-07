from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import image_correction.cli as cli_module
from image_correction.cli import main
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from tests.support.embedding_service_profile import embedding_service_payload


def test_doctor_reports_project_environment_without_checking_secret_values(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    synthetic_root = project_tmp / "synthetic_doctor_root"
    configs_dir = synthetic_root / "configs"
    configs_dir.mkdir(parents=True, exist_ok=True)
    (configs_dir / "dev.yaml").write_text(
        (project_root / "configs" / "dev.yaml").read_text(encoding="utf-8"), encoding="utf-8"
    )
    venv_dir = synthetic_root / ".venv"
    venv_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(sys, "prefix", str(venv_dir))

    result = main(["doctor", "--project-root", str(synthetic_root), "--config", "configs/dev.yaml"])
    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert result == 0
    assert payload["status"] == "ok"
    assert payload["credential_values_checked"] is False
    assert payload["models_loaded"] is False
    # R-256: the dev profile qualifies the vlm route without attesting it.
    assert payload["count_verification"] == {
        "route": "vlm",
        "use": "qualify_only",
        "enforcement": {"generation": "qualified_route", "editor_placed_add": "qualified_route"},
    }


def test_doctor_reports_missing_venv_clearly(
    project_root: Path,
    project_tmp: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    synthetic_root = project_tmp / "synthetic_no_venv_root"
    configs_dir = synthetic_root / "configs"
    configs_dir.mkdir(parents=True, exist_ok=True)
    (configs_dir / "dev.yaml").write_text(
        (project_root / "configs" / "dev.yaml").read_text(encoding="utf-8"), encoding="utf-8"
    )

    result = main(["doctor", "--project-root", str(synthetic_root), "--config", "configs/dev.yaml"])
    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert result == 2
    assert payload["status"] == "failed"
    assert payload["reason"] == "configuration_or_environment"


def test_doctor_refuses_an_interpreter_outside_the_project_venv(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    synthetic_root = project_tmp / "synthetic_mismatch_root"
    configs_dir = synthetic_root / "configs"
    configs_dir.mkdir(parents=True, exist_ok=True)
    (configs_dir / "dev.yaml").write_text(
        (project_root / "configs" / "dev.yaml").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (synthetic_root / ".venv").mkdir(parents=True, exist_ok=True)
    other_environment = project_tmp / "other_environment"
    other_environment.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(sys, "prefix", str(other_environment))

    result = main(["doctor", "--project-root", str(synthetic_root), "--config", "configs/dev.yaml"])
    payload = json.loads(capsys.readouterr().out)

    assert result == 2
    assert payload == {"status": "failed", "reason": "configuration_or_environment"}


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


def test_knowledge_serve_truthfully_refuses_uninjected_trusted_gateway_profile(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    real_serve = cli_module.serve_curator_service

    async def never_loaded(_settings: object, *, device_id: int) -> object:
        raise AssertionError("the refused listener must not load a model")

    # The H200 profile binds an external embedding (decision 426), so the listener reaches the
    # trusted-gateway refusal; the labelled factory is kept in case a managed profile returns.
    monkeypatch.setattr(
        cli_module,
        "serve_curator_service",
        lambda resolved: real_serve(resolved, managed_embedding_backend_factory=never_loaded),
    )

    result = main(
        [
            "knowledge-serve",
            "--project-root",
            str(project_root),
            "--config",
            "configs/linux-h200.yaml",
        ]
    )
    payload = json.loads(capsys.readouterr().out)

    assert result == 2
    assert payload == {
        "status": "unsupported",
        "reason": "trusted_gateway_integration_required",
    }


def test_knowledge_serve_refuses_an_in_process_managed_embedding(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)

    # The tracked dev and H200 profiles bind the external embedding service (decision 426); this
    # example still carries the managed in-process knowledge embedding the listener refuses.
    result = main(
        [
            "knowledge-serve",
            "--project-root",
            str(project_root),
            "--config",
            "configs/r1-white-mug-e2e.example.yaml",
        ]
    )

    assert result == 2
    assert json.loads(capsys.readouterr().out) == {
        "status": "failed",
        "reason": "knowledge_service_setup",
    }


EMBEDDING_PROFILE = "configs/services/embedding.example.yaml"


def _download_enabled_embedding_profile(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> str:
    """The standalone embedding example with artifact download authorised.

    A profile outside the approved configuration directories cannot be loaded by path, so the
    resolved settings are handed to the CLI loader instead.
    """

    payload = embedding_service_payload(project_root)
    payload["model_setup"].update(download_missing=True, allow_network=True)
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_tmp)
    monkeypatch.setattr(cli_module, "load_runtime_settings", lambda *_args, **_kwargs: resolved)
    return EMBEDDING_PROFILE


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
            "configs/services/embedding.example.yaml",
        ]
    )

    assert result == 0
    assert len(observed) == 1


def test_embedding_bootstrap_consumes_explicit_policy_without_loading_model(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: list[dict[str, object]] = []

    def bootstrap(_settings: object, **kwargs: object) -> object:
        observed.append(kwargs)
        return SimpleNamespace(manifest_sha256="a" * 64, downloaded=False)

    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    # The committed embedding example is the Qwen3-VL-Embedding-2B family (decision 560).
    monkeypatch.setattr(cli_module, "bootstrap_qwen3_vl_embedding_snapshot", bootstrap)

    result = main(
        [
            "embedding-bootstrap",
            "--project-root",
            str(project_root),
            "--config",
            EMBEDDING_PROFILE,
        ]
    )
    payload = json.loads(capsys.readouterr().out)

    assert result == 0 and len(observed) == 1
    assert observed[0]["policy"].enabled is False
    assert observed[0]["secret_loader"] is None
    assert payload["embedding"]["runtime_offline_only"] is True
    assert payload["credential_mode"] == "anonymous"
    assert payload["model_loaded"] is False


def test_embedding_bootstrap_rejects_external_or_unconfirmed_token_mode(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    for name in ("bootstrap_qwen3_embedding_snapshot", "bootstrap_qwen3_vl_embedding_snapshot"):
        monkeypatch.setattr(
            cli_module,
            name,
            lambda *_args, **_kwargs: (_ for _ in ()).throw(
                AssertionError("bootstrap must not run")
            ),
        )

    external = main(
        [
            "embedding-bootstrap",
            "--project-root",
            str(project_root),
            "--config",
            "configs/external-knowledge.example.yaml",
        ]
    )
    assert external == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "embedding_artifact_setup"

    token_without_download = main(
        [
            "embedding-bootstrap",
            "--project-root",
            str(project_root),
            "--config",
            EMBEDDING_PROFILE,
            "--use-hf-token",
        ]
    )
    assert token_without_download == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "embedding_artifact_setup"


def test_embedding_bootstrap_passes_opaque_token_loader_only_when_confirmed(
    project_root: Path,
    project_tmp: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: list[dict[str, object]] = []
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    monkeypatch.setattr(
        cli_module,
        "bootstrap_qwen3_embedding_snapshot",
        lambda _settings, **kwargs: (
            observed.append(kwargs) or SimpleNamespace(manifest_sha256="b" * 64, downloaded=True)
        ),
    )

    result = main(
        [
            "embedding-bootstrap",
            "--project-root",
            str(project_root),
            "--config",
            _download_enabled_embedding_profile(project_root, project_tmp, monkeypatch),
            "--download",
            "--use-hf-token",
        ]
    )
    payload = json.loads(capsys.readouterr().out)

    assert result == 0 and len(observed) == 1
    assert observed[0]["policy"].enabled is True
    assert observed[0]["secret_loader"] is not None
    assert payload["credential_mode"] == "token"
    assert payload["secrets_exposed"] is False


def test_embedding_live_smoke_requires_confirmation_and_reports_evidence(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[object] = []

    async def run(resolved: object, *, output_directory: Path) -> object:
        calls.append((resolved, output_directory))
        return SimpleNamespace(
            passed=True,
            schema_version="embedding-live-smoke-v3",
            semantic_smoke_passed=True,
            concurrency_passed=True,
            vram_released=True,
            service_closed=True,
            evidence_path="runs/embedding/evidence.json",
        )

    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    monkeypatch.setattr(cli_module, "run_managed_embedding_live_smoke", run)
    common = [
        "embedding-live-smoke",
        "--project-root",
        str(project_root),
        "--config",
        "configs/services/embedding.example.yaml",
        "--output-dir",
        "runs/embedding",
    ]

    assert main(common) == 2
    assert not calls
    assert json.loads(capsys.readouterr().out)["reason"] == "embedding_live_smoke"

    assert main([*common, "--confirm-live"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert len(calls) == 1
    assert payload["status"] == "passed"
    assert payload["evidence_path"] == "runs/embedding/evidence.json"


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

    configs: list[Any] = []

    class FakeBuilder:
        def __init__(self, _paths: object, config: Any) -> None:
            configs.append(config)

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
            "--build-timeout-seconds",
            "900",
            "--cuda-architecture",
            "90",
        ]
    )
    payload = json.loads(capsys.readouterr().out)

    assert result == 0
    assert payload["runtime"]["mode"] == "source_build"
    assert payload["runtime"]["acquired"] is True
    assert (configs[0].parallel_jobs, configs[0].timeout_seconds) == (4, 900.0)


@pytest.mark.parametrize(
    "given",
    [[], ["--build-jobs", "4"], ["--build-timeout-seconds", "900"]],
)
def test_qwen_bootstrap_source_build_requires_explicit_jobs_and_deadline(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    given: list[str],
) -> None:
    started: list[object] = []

    class RefusedBuilder:
        def __init__(self, *args: object, **_kwargs: object) -> None:
            started.append(args)
            raise RuntimeError("stop")

    monkeypatch.setattr(cli_module, "ArtifactBootstrapper", FakeBootstrapper)
    monkeypatch.setattr(cli_module, "LlamaSourceBuilder", RefusedBuilder)
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)

    result = main(
        [
            "qwen-bootstrap",
            "--project-root",
            str(project_root),
            "--config",
            "configs/linux-h200.yaml",
            "--download",
            *given,
        ]
    )

    assert result == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "artifact_setup"
    # The refusal comes before the builder exists, not from a failed build.
    assert started == []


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
            "--resource-cadence-seconds",
            "0.4",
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

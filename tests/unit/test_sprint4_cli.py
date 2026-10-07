"""CLI tests for explicit Sprint 4 editor and replay hooks."""

from __future__ import annotations

import json
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

import image_correction.cli as cli_module
import image_correction.correction_production as _cli_correction_production
import image_correction.correction_runtime as _cli_correction_runtime
import image_correction.editor_artifacts as _cli_editor_artifacts
import image_correction.editor_concurrency_smoke as _cli_editor_concurrency_smoke
import image_correction.editor_smoke as _cli_editor_smoke
import image_correction.flux2_artifacts as _cli_flux2_artifacts
import image_correction.flux2_smoke as _cli_flux2_smoke
import image_correction.managed_service_server as _cli_managed_service_server
import image_correction.r1_cli_manifests as _cli_r1_cli_manifests
from image_correction.cli import (
    EditorLiveSmokeResult,
    main,
)


def test_editor_bootstrap_is_offline_verification_only(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    verified: list[object] = []
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    monkeypatch.setattr(
        _cli_editor_artifacts,
        "verify_sdxl_inpaint_snapshot",
        lambda paths: verified.append(paths) or project_root / "models" / "sdxl",
    )

    result = main(
        [
            "editor-bootstrap",
            "--project-root",
            str(project_root),
            "--config",
            "configs/dev.yaml",
        ]
    )
    payload = json.loads(capsys.readouterr().out)

    assert result == 0 and verified
    assert payload == {
        "artifact_acquisition_permitted": False,
        "artifact_verified": True,
        "credential_mode": "not_used",
        "model_loaded": False,
        "runtime_offline_only": True,
        "secrets_exposed": False,
        "status": "ok",
    }


def test_flux_editor_bootstrap_requires_explicit_download_and_opaque_token_loader(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    monkeypatch.setattr(
        _cli_flux2_artifacts,
        "bootstrap_flux2_artifact_bundle",
        lambda _paths, **kwargs: calls.append(kwargs) or object(),
    )

    result = main(
        [
            "editor-bootstrap",
            "--project-root",
            str(project_root),
            "--config",
            "configs/flux2-klein-native-mask.example.yaml",
            "--download",
            "--use-hf-token",
        ]
    )
    payload = json.loads(capsys.readouterr().out)

    assert result == 0 and len(calls) == 1
    assert calls[0]["allow_download"] is True
    assert calls[0]["use_hf_token"] is True
    assert calls[0]["hf_token_path"] == "./.secrets/huggingface.token"
    assert calls[0]["secret_loader"] is not None
    assert payload["credential_mode"] == "token"
    assert payload["secrets_exposed"] is False


class FakeProjectPaths:
    def resolve(
        self,
        value: Path,
        *,
        approved_directories: set[str],
        require_exists: bool = False,
    ) -> Path:
        assert approved_directories == {"runs"}
        assert not str(value).startswith(("http:", "https:", ".."))
        assert require_exists in {True, False}
        return Path("runs") / value.name


def fake_resolved() -> object:
    return SimpleNamespace(
        project_paths=FakeProjectPaths(),
        settings=SimpleNamespace(
            editor=SimpleNamespace(
                local=SimpleNamespace(
                    deployment_mode="managed_local",
                    backend="sdxl_inpainting",
                    service=SimpleNamespace(service_id="sdxl-editor"),
                )
            )
        ),
    )


def test_editor_live_smoke_requires_confirmation_and_uses_configured_runner(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli_module, "load_runtime_settings", lambda *_args: fake_resolved())
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    argv = [
        "editor-live-smoke",
        "--request-manifest",
        "runs/request.json",
        "--output-dir",
        "runs/editor-smoke",
    ]

    assert main(argv) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "editor_live_smoke"

    calls: list[tuple[str, Path]] = []
    monkeypatch.setattr(
        _cli_r1_cli_manifests,
        "load_editor_live_smoke_manifest",
        lambda _resolved, _path: SimpleNamespace(
            source=SimpleNamespace(path="runs/source.png"),
            service_id="sdxl-editor",
            backend="sdxl_inpainting",
        ),
    )
    monkeypatch.setattr(
        _cli_r1_cli_manifests,
        "resolve_managed_output_path",
        lambda _resolved, value: Path("runs") / Path(value).name,
    )
    monkeypatch.setattr(
        _cli_managed_service_server,
        "managed_runtime_environment",
        lambda *_args: nullcontext(),
    )
    monkeypatch.setattr(
        _cli_editor_smoke,
        "run_sdxl_editor_live_smoke",
        lambda _resolved, *, source_image, output_directory: (
            calls.append((source_image, output_directory))
            or EditorLiveSmokeResult(
                passed=True,
                case_count=2,
                concurrent_overlap_observed=True,
                service_stopped=True,
            )
        ),
    )

    assert main([*argv, "--confirm-live"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["evidence_type"] == "gpu_live"
    assert payload["concurrent_overlap_observed"] is True
    assert payload["service_stopped"] is True
    assert calls == [("runs/source.png", Path("runs/editor-smoke"))]


def test_managed_service_commands_dispatch_only_validated_runtime(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = fake_resolved()
    resolved.settings.segmentation = SimpleNamespace()  # type: ignore[attr-defined]
    monkeypatch.setattr(cli_module, "load_runtime_settings", lambda *_args: resolved)
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    calls: list[tuple[str, str | None]] = []
    monkeypatch.setattr(
        _cli_managed_service_server,
        "serve_sam3_service",
        lambda _resolved: calls.append(("sam3", None)),
    )
    monkeypatch.setattr(
        _cli_managed_service_server,
        "serve_editor_service",
        lambda _resolved, *, service_id: calls.append(("editor", service_id)),
    )
    monkeypatch.setattr(
        _cli_correction_production,
        "serve_correction_jobs",
        lambda _resolved: calls.append(("correction", None)),
    )

    assert main(["sam3-serve"]) == 0
    assert main(["editor-serve", "--service-id", "sdxl-editor"]) == 0
    assert main(["correction-serve"]) == 0
    assert capsys.readouterr().out == ""
    assert calls == [("sam3", None), ("editor", "sdxl-editor"), ("correction", None)]


def test_correction_serve_reports_missing_trusted_gateway_integration(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = fake_resolved()
    monkeypatch.setattr(cli_module, "load_runtime_settings", lambda *_args: resolved)
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    monkeypatch.setattr(
        _cli_correction_production,
        "serve_correction_jobs",
        lambda _resolved: (_ for _ in ()).throw(
            _cli_correction_production.CorrectionTrustedGatewayIntegrationRequiredError(
                "authorizer required"
            )
        ),
    )

    assert main(["correction-serve"]) == 2
    assert json.loads(capsys.readouterr().out) == {
        "status": "unsupported",
        "reason": "trusted_gateway_integration_required",
    }


def test_correction_retention_plan_is_bounded_and_non_destructive(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    resolved = fake_resolved()
    resolved.settings.correction = SimpleNamespace(  # type: ignore[attr-defined]
        store=SimpleNamespace(retention_seconds=37)
    )
    terminal = SimpleNamespace(value="cancelled", is_terminal=True)
    job = SimpleNamespace(
        job_id="job-1",
        actor_id="actor-1",
        state=terminal,
        updated_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    store = SimpleNamespace(get_job=lambda job_id: job if job_id == "job-1" else None)
    monkeypatch.setattr(cli_module, "load_runtime_settings", lambda *_args: resolved)
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    monkeypatch.setattr(
        _cli_correction_production, "correction_retention_plan", lambda _resolved: ("job-1",)
    )
    monkeypatch.setattr(
        _cli_correction_runtime, "correction_store_from_runtime", lambda _resolved: store
    )

    result = main(["correction-retention-plan"])
    payload = json.loads(capsys.readouterr().out)

    assert result == 0
    assert payload["retention_seconds"] == 37
    assert payload["candidate_count"] == 1
    assert payload["destructive_action_performed"] is False
    assert payload["jobs"] == [
        {
            "actor_id": "actor-1",
            "job_id": "job-1",
            "state": "cancelled",
            "updated_at": "2026-01-01T00:00:00+00:00",
        }
    ]


def test_flux2_live_qualification_requires_explicit_live_confirmation(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(
        _cli_flux2_smoke,
        "run_flux2_live_qualification",
        lambda *_args, **_kwargs: calls.append("unexpected"),
    )

    result = main(
        [
            "flux2-live-qualification",
            "--config",
            "configs/dev.yaml",
            "--route-id",
            "flux2-klein",
            "--source-image",
            "runs/source.png",
            "--prompt",
            "replace only the masked region",
            "--output-dir",
            "runs/flux-live",
        ]
    )

    assert result == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "flux2_live_qualification"
    assert not calls


def test_flux2_live_qualification_binds_named_route_and_forwards_prompt(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    root = Path(__file__).resolve().parents[2]
    actual = cli_module.load_runtime_settings(Path("configs/dev.yaml"), root)
    monkeypatch.setattr(cli_module, "load_runtime_settings", lambda *_args: actual)
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    calls: list[tuple[object, dict[str, object]]] = []

    def run(resolved: object, **kwargs: object) -> object:
        calls.append((resolved, kwargs))
        return SimpleNamespace(
            evidence_type="gpu_live", cases=(1, 2), compatible_two_item_microbatch_observed=True
        )

    monkeypatch.setattr(_cli_flux2_smoke, "run_flux2_live_qualification", run)
    argv = [
        "flux2-live-qualification",
        "--project-root",
        str(root),
        "--config",
        "configs/dev.yaml",
        "--route-id",
        "flux2-klein",
        "--source-image",
        "runs/source.png",
        "--prompt",
        "replace only the masked region",
        "--output-dir",
        "runs/flux-live",
        "--confirm-live",
    ]
    assert actual.settings.editor.local.backend == "sdxl_inpainting"
    result = main(argv)

    assert result == 0
    resolved, kwargs = calls[0]
    assert resolved.settings.editor.local.backend == "flux2_klein_native_mask"
    assert resolved.settings.editor.local.service.service_id == "flux2-klein-editor"
    assert kwargs["prompt"] == "replace only the masked region"
    assert json.loads(capsys.readouterr().out)["case_count"] == 2
    argv[argv.index("flux2-klein")] = "sdxl"
    assert main(argv) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "flux2_live_qualification"
    assert len(calls) == 1


def test_sdxl_service_qualification_binds_the_sdxl_route_under_its_runtime(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2 P4a: the SDXL service qualification is a confirmed, route-bound CLI command."""

    root = Path(__file__).resolve().parents[2]
    actual = cli_module.load_runtime_settings(Path("configs/dev.yaml"), root)
    monkeypatch.setattr(cli_module, "load_runtime_settings", lambda *_args: actual)
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    calls: list[tuple[object, object, object]] = []
    environments: list[str] = []

    def environment(_resolved: object, service_id: str) -> object:
        environments.append(service_id)
        return nullcontext()

    def run(resolved: object, base_report: object, output_dir: object) -> object:
        calls.append((resolved, base_report, output_dir))
        return SimpleNamespace(
            passed=True, case_count=2, concurrent_overlap_observed=True, service_stopped=True
        )

    monkeypatch.setattr(_cli_managed_service_server, "managed_runtime_environment", environment)
    monkeypatch.setattr(
        _cli_editor_concurrency_smoke, "run_sdxl_editor_service_concurrency_smoke", run
    )
    argv = [
        "sdxl-service-qualification",
        "--project-root",
        str(root),
        "--config",
        "configs/dev.yaml",
        "--route-id",
        "sdxl",
        "--base-report",
        "runs/sdxl-base/editor-live-smoke.json",
        "--output-dir",
        "runs/sdxl-service",
    ]
    # Without --confirm-live nothing loads or runs.
    assert main(argv) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "sdxl_service_qualification"
    assert not calls and not environments

    assert main([*argv, "--confirm-live"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload == {
        "case_count": 2,
        "concurrent_overlap_observed": True,
        "evidence_type": "gpu_live",
        "service_stopped": True,
        "status": "passed",
    }
    resolved, base_report, output_dir = calls[0]
    assert resolved.settings.editor.local.backend == "sdxl_inpainting"  # type: ignore[attr-defined]
    assert base_report == Path("runs/sdxl-base/editor-live-smoke.json")
    assert output_dir == Path("runs/sdxl-service")
    assert environments == ["sdxl-editor"]

    # A route of another backend is refused before the runner.
    wrong = [*argv, "--confirm-live"]
    wrong[wrong.index("sdxl")] = "flux2-klein"
    assert main(wrong) == 2
    assert len(calls) == 1
    capsys.readouterr()

    # A failed run reports failure with a distinct exit code.
    monkeypatch.setattr(
        _cli_editor_concurrency_smoke,
        "run_sdxl_editor_service_concurrency_smoke",
        lambda *_args: SimpleNamespace(
            passed=False, case_count=2, concurrent_overlap_observed=False, service_stopped=True
        ),
    )
    assert main([*argv, "--confirm-live"]) == 3
    assert json.loads(capsys.readouterr().out)["status"] == "failed"


def test_editor_live_smoke_manifest_command_reports_only_bound_digests(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """R2 P4a: the manifest command forwards its paths and never echoes them on failure."""

    monkeypatch.setattr(cli_module, "load_runtime_settings", lambda *_args: fake_resolved())
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    seen: list[dict[str, object]] = []

    def write(_resolved: object, **kwargs: object) -> object:
        seen.append(kwargs)
        return SimpleNamespace(
            schema_version="r1-editor-live-smoke-v1",
            service_id="sdxl-editor",
            config_sha256="c" * 64,
            source=SimpleNamespace(
                path="runs/smoke/source.png", descriptor=SimpleNamespace(sha256="d" * 64)
            ),
        )

    monkeypatch.setattr(_cli_r1_cli_manifests, "write_editor_live_smoke_manifest", write)
    argv = [
        "editor-live-smoke-manifest",
        "--service-id",
        "sdxl-editor",
        "--source-image",
        "runs/smoke/source.png",
        "--manifest",
        "runs/smoke/request.json",
    ]
    assert main(argv) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "written" and payload["config_sha256"] == "c" * 64
    assert payload["source_sha256"] == "d" * 64
    assert seen == [
        {
            "service_id": "sdxl-editor",
            "source_path": Path("runs/smoke/source.png"),
            "manifest_path": Path("runs/smoke/request.json"),
        }
    ]

    def refuse(_resolved: object, **_kwargs: object) -> object:
        raise _cli_r1_cli_manifests.R1ManifestError("editor smoke manifest source is invalid")

    monkeypatch.setattr(_cli_r1_cli_manifests, "write_editor_live_smoke_manifest", refuse)
    private = [*argv[:-1], "runs/private-request-name.json"]
    assert main(private) == 2
    output = capsys.readouterr().out
    assert json.loads(output)["reason"] == "editor_live_smoke_manifest"
    assert "private-request-name" not in output


def test_verify_replay_uses_bound_importer_and_never_echoes_manifest_path(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli_module, "load_runtime_settings", lambda *_args: fake_resolved())
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    marker = "private-replay-name.json"
    seen: list[Path] = []
    monkeypatch.setattr(
        _cli_r1_cli_manifests,
        "import_verify_replay_manifest",
        lambda _resolved, manifest: (
            seen.append(manifest) or SimpleNamespace(verification_count=3, luna_replay_count=1)
        ),
    )

    result = main(["verify-replay", "--replay-manifest", f"runs/{marker}"])
    output = capsys.readouterr().out
    payload = json.loads(output)

    assert result == 0
    assert payload["evidence_type"] == "reviewed_replay"
    assert payload["models_loaded"] is False
    assert payload["luna_replay_count"] == 1
    assert marker not in output
    assert seen == [Path("runs") / marker]


@pytest.mark.parametrize(
    "command",
    [
        ["editor-live-smoke", "--request-manifest", "https://bad", "--output-dir", "runs/x"],
        ["verify-replay", "--replay-manifest", "../private.json"],
    ],
)
def test_sprint4_cli_failures_redact_paths_and_do_not_run_runtimes(
    command: list[str],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli_module, "load_runtime_settings", lambda *_args: fake_resolved())
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    calls: list[str] = []
    monkeypatch.setattr(
        _cli_editor_smoke,
        "run_sdxl_editor_live_smoke",
        lambda *_args, **_kwargs: calls.append("editor"),
    )
    monkeypatch.setattr(
        _cli_r1_cli_manifests,
        "import_verify_replay_manifest",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(ValueError("invalid manifest")),
    )
    argv = [*command]
    if argv[0] == "editor-live-smoke":
        argv.append("--confirm-live")
    result = main(argv)
    output = capsys.readouterr().out

    assert result == 2
    assert "https://bad" not in output and "../private.json" not in output
    assert not calls

"""CLI tests for explicit Sprint 4 editor and replay hooks."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import image_correction.cli as cli_module
from image_correction.cli import (
    EditorLiveSmokeResult,
    ExplicitCliHooks,
    VerifyReplayResult,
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
        cli_module,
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
        cli_module,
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
        settings=SimpleNamespace(editor=SimpleNamespace(local=SimpleNamespace())),
    )


def test_editor_live_smoke_requires_confirmation_and_injected_hook(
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

    calls: list[tuple[Path, Path]] = []

    def hook(_resolved: object, request: Path, output: Path) -> EditorLiveSmokeResult:
        calls.append((request, output))
        return EditorLiveSmokeResult(
            passed=True,
            case_count=2,
            concurrent_overlap_observed=True,
            service_stopped=True,
        )

    assert main([*argv, "--confirm-live"], hooks=ExplicitCliHooks(editor_live_smoke=hook)) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["evidence_type"] == "gpu_live"
    assert payload["concurrent_overlap_observed"] is True
    assert payload["service_stopped"] is True
    assert calls == [(Path("runs/request.json"), Path("runs/editor-smoke"))]


def test_flux2_private_qualification_requires_two_explicit_acknowledgements(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(
        cli_module,
        "run_flux2_private_qualification",
        lambda *_args, **_kwargs: calls.append("unexpected"),
    )

    result = main(
        [
            "flux2-private-qualification",
            "--source-image",
            "runs/source.png",
            "--output-dir",
            "runs/flux-private",
        ]
    )

    assert result == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "flux2_private_qualification"
    assert not calls


def test_flux2_private_qualification_forwards_explicit_prompt(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli_module, "load_runtime_settings", lambda *_args: fake_resolved())
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    calls: list[dict[str, object]] = []

    def run(_resolved: object, **kwargs: object) -> object:
        calls.append(kwargs)
        return SimpleNamespace(cases=(1, 2), compatible_two_item_microbatch_observed=True)

    monkeypatch.setattr(cli_module, "run_flux2_private_qualification", run)
    result = main(
        [
            "flux2-private-qualification",
            "--source-image",
            "runs/source.png",
            "--prompt",
            "replace only the masked region",
            "--output-dir",
            "runs/flux-private",
            "--confirm-private-evaluation",
            "--acknowledge-license-ambiguity",
        ]
    )

    assert result == 0
    assert calls[0]["prompt"] == "replace only the masked region"
    assert json.loads(capsys.readouterr().out)["case_count"] == 2


def test_verify_replay_is_bounded_injected_and_never_echoes_manifest_path(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli_module, "load_runtime_settings", lambda *_args: fake_resolved())
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    marker = "private-replay-name.json"
    seen: list[Path] = []

    def hook(_resolved: object, manifest: Path) -> VerifyReplayResult:
        seen.append(manifest)
        return VerifyReplayResult(
            passed=True,
            verification_count=3,
            luna_replay_count=1,
        )

    result = main(
        ["verify-replay", "--replay-manifest", f"runs/{marker}"],
        hooks=ExplicitCliHooks(verify_replay=hook),
    )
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
def test_sprint4_cli_failures_redact_paths_and_do_not_run_hooks(
    command: list[str],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli_module, "load_runtime_settings", lambda *_args: fake_resolved())
    monkeypatch.setattr(cli_module, "_require_project_environment", lambda _resolved: None)
    calls: list[str] = []
    hooks = ExplicitCliHooks(
        editor_live_smoke=lambda *_args: calls.append("editor"),  # type: ignore[arg-type]
        verify_replay=lambda *_args: calls.append("replay"),  # type: ignore[arg-type]
    )
    argv = [*command]
    if argv[0] == "editor-live-smoke":
        argv.append("--confirm-live")
    result = main(argv, hooks=hooks)
    output = capsys.readouterr().out

    assert result == 2
    assert "https://bad" not in output and "../private.json" not in output
    assert not calls

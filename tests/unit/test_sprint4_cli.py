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
        "artifact_verified": True,
        "model_loaded": False,
        "offline_only": True,
        "secrets_checked": False,
        "status": "ok",
    }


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

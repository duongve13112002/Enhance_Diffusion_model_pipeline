from __future__ import annotations

import json
from pathlib import Path

import pytest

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


@pytest.mark.parametrize("config", ["README.md", "../outside.yaml"])
def test_doctor_redacts_invalid_project_or_config_paths(
    project_root: Path,
    capsys: pytest.CaptureFixture[str],
    config: str,
) -> None:
    result = main(
        ["doctor", "--project-root", str(project_root), "--config", config]
    )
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

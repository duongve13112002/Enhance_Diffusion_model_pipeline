"""Real pytest startup refusals; no delayed traceback timer is ever armed."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("source", ["override", "ini"])
@pytest.mark.parametrize("timeout", ["0", "0.01"])
def test_pytest_refuses_positive_faulthandler_timeout_before_collection(
    tmp_path: Path, source: str, timeout: str
) -> None:
    root = Path(__file__).resolve().parents[2]
    configuration = tmp_path / "pytest.ini"
    configuration.write_text(
        "[pytest]\n" + (f"faulthandler_timeout = {timeout}\n" if source == "ini" else ""),
        encoding="utf-8",
    )
    source_root = (root / "src").as_posix()
    environment = os.environ.copy()
    environment.update(PYTHONPATH=source_root, PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
    origin = subprocess.run(
        [
            sys.executable,
            "-s",
            "-B",
            "-c",
            "import image_correction, os; from pathlib import Path; "
            "assert Path(image_correction.__file__).resolve().parent.parent == "
            "Path(os.environ['PYTHONPATH']).resolve()",
        ],
        cwd=root,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert origin.returncode == 0, origin.stderr
    command = [
        sys.executable,
        "-s",
        "-B",
        "-X",
        "faulthandler",
        "-m",
        "pytest",
        "--collect-only",
        "-q",
        "-n",
        "0",
        "-c",
        str(configuration),
        "--confcutdir",
        str(root),
        "-o",
        f"pythonpath={source_root}",
        "-o",
        f"cache_dir={(tmp_path / 'cache').as_posix()}",
        "--basetemp",
        str(tmp_path / "child-temp"),
        str(Path(__file__).resolve()),
    ]
    if source == "override":
        command.extend(["-o", f"faulthandler_timeout={timeout}"])
    result = subprocess.run(
        command, cwd=root, env=environment, capture_output=True, text=True, timeout=60
    )
    if timeout == "0":
        assert result.returncode == 0, result.stdout + result.stderr
        assert "4 tests collected" in result.stdout
    else:
        assert result.returncode == pytest.ExitCode.USAGE_ERROR, result.stdout + result.stderr
        assert "faulthandler_timeout must be <= 0" in result.stderr
        assert "tests collected" not in result.stdout

"""Real pytest startup refusals; no delayed traceback timer is ever armed."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.support.pytest_safety import faulthandler_timeout_refusal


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
    if timeout == "0" or sys.platform != "win32":
        # Linux has no delayed-timer crash, so only Windows refuses a positive timeout.
        assert result.returncode == 0, result.stdout + result.stderr
        assert re.search(r"\d+ tests? collected", result.stdout), result.stdout
    else:
        assert result.returncode == pytest.ExitCode.USAGE_ERROR, result.stdout + result.stderr
        assert "faulthandler_timeout must be <= 0" in result.stderr
        assert "tests collected" not in result.stdout


@pytest.mark.parametrize("timeout", ["0.01", "900", 900, 0.5])
def test_a_positive_timeout_is_refused_on_windows_only(timeout: str | float) -> None:
    message = faulthandler_timeout_refusal(timeout, "win32")
    assert message is not None and "faulthandler_timeout must be <= 0" in message
    for platform in ("linux", "darwin"):
        assert faulthandler_timeout_refusal(timeout, platform) is None


@pytest.mark.parametrize("platform", ["win32", "linux", "darwin"])
@pytest.mark.parametrize("timeout", [None, "", "0", 0, -1, "-1"])
def test_no_timer_is_accepted_everywhere(platform: str, timeout: str | float | None) -> None:
    assert faulthandler_timeout_refusal(timeout, platform) is None


def test_the_guard_reads_the_running_platform() -> None:
    # tests/conftest.py passes ``sys.platform`` itself; the helper only compares names.
    root = Path(__file__).resolve().parents[2]
    source = (root / "tests" / "conftest.py").read_text(encoding="utf-8")
    assert "faulthandler_timeout_refusal(config.getini(" in source
    assert "sys.platform)" in source

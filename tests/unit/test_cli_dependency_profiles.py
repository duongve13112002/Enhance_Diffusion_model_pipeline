"""Declared service import closures in fresh canonical-Python subprocesses."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

import image_correction

ROOT = Path(__file__).resolve().parents[2]


def test_source_origin() -> None:
    assert (
        Path(image_correction.__file__).resolve().parent.parent
        == Path(os.environ["PYTHONPATH"]).resolve()
    )


@pytest.mark.parametrize(
    "profile,mode",
    [
        ("gemma", "embedding"),
        ("gemma", "child"),
        ("gemma", "child-titled"),
        ("embedding", "embedding"),
        ("embedding", "child"),
        ("knowledge", "knowledge-serve"),
        ("correction", "correction-serve"),
        ("editor", "editor-serve"),
        ("sam3", "sam3-serve"),
        ("vlm", "vlm-serve"),
    ],
)
def test_declared_profile_entry(profile: str, mode: str, tmp_path: Path) -> None:
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "tests/helpers/cli_profile_probe.py"),
            "--profile",
            profile,
            "--mode",
            mode,
            "--scratch",
            str(tmp_path),
        ],
        cwd=ROOT,
        env=os.environ.copy(),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    (tmp_path / "probe-output.txt").write_text(result.stdout + result.stderr, encoding="utf-8")
    assert result.returncode == 0, result.stdout + result.stderr
    assert '"status": "ok"' in result.stdout

"""Execute only the runbook hash gate with synthetic artifacts; no Git or live calls."""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FROZEN = {
    "heldout": "2813e95fd95e2974b2e01b88220e32fd7f9ab5120e17a4fd03ecaa891cd05aef",
    "tuning": "79267aa77ecaa10b37d693f6bcd8931f9d09482bda2bca4717e94302b36ff0ea",
    "patchC": "9f32c2be97e867dd7c32aaa5efa7d5b306f01b18a906e5d4ce44d232a8d84c64",
    "patchX": "c177d9e7e3ec1b58cbc42637c71f669df0cb20884e70c264e0e946bc552df60a",
}


@pytest.mark.parametrize("changed", [None, *FROZEN])
def test_preparation_hash_gate_stops_before_git(project_tmp: Path, changed: str | None) -> None:
    shell = shutil.which("pwsh") or shutil.which("powershell")
    if shell is None:
        pytest.skip("PowerShell unavailable; runbook execution requires PowerShell")
    runbook = (ROOT / "tasks/archive/closed-20261231/R2_WP13_PHASE_B_RUNBOOK.md").read_text(
        encoding="utf-8-sig"
    )
    preparation = re.findall(r"```powershell\n(.*?)```", runbook, re.DOTALL)[0]
    start = preparation.index("function Assert-FrozenHashes")
    end = preparation.index("Invoke-ProjectPython -m pytest")
    gate = preparation[start:end]
    assert preparation.index("Assert-FrozenHashes\n") < preparation.index("Invoke-Git apply")
    assignments = []
    for name, digest in FROZEN.items():
        assert f"@(${name}, '{digest}')" in gate
        data = name.encode()
        fixture = project_tmp / name
        fixture.write_bytes(data + (b"changed" if name == changed else b""))
        assignments.append(f"${name} = '{fixture.as_posix().replace(chr(39), chr(39) * 2)}'")
        gate = gate.replace(digest, hashlib.sha256(data).hexdigest())
    script = project_tmp / "hash-gate.ps1"
    script.write_text(
        "$ErrorActionPreference = 'Stop'\n"
        + "\n".join(assignments)
        + "\nfunction Invoke-Git { Write-Output 'GIT_REACHED' }\n"
        + gate,
        encoding="utf-8-sig",
    )
    result = subprocess.run(
        [shell, "-NoProfile", "-NonInteractive", "-File", str(script)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if changed is None:
        assert result.returncode == 0, result.stderr
        assert result.stdout.count("GIT_REACHED") == 2
    else:
        assert result.returncode != 0
        assert "Frozen SHA-256 mismatch" in result.stderr
        assert "GIT_REACHED" not in result.stdout

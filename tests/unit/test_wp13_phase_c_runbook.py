"""Verify the Phase C frozen-hash gate without applying a candidate patch."""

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
    "patchD": "455d041fec65a7c4a99eee22b1bfc3bdce78ae7ccaf0399d0f9a7a25dca72896",
    "v09score": "94b3b380b035889d69f5a5f03b7703b7cb55153bed10a49a9d5694af4092d1bd",
    "v09manifest": "b8df6d5b72c3b75525fdf9f36bb2df8472621c97d14ee2ef3b862dc47e779ff0",
}


@pytest.mark.parametrize("changed", [None, *FROZEN])
def test_phase_c_frozen_hash_gate(project_tmp: Path, changed: str | None) -> None:
    shell = shutil.which("pwsh") or shutil.which("powershell")
    if shell is None:
        pytest.skip("PowerShell unavailable; runbook execution requires PowerShell")
    addendum = (ROOT / "tasks/archive/closed-20261231/R2_WP13_PHASE_C_ADDENDUM.md").read_text(
        encoding="utf-8"
    )
    preparation = re.findall(r"```powershell\n(.*?)```", addendum, re.DOTALL)[0]
    gate = preparation[preparation.index("function Assert-FrozenHashes") :]
    assert preparation.index("Assert-FrozenHashes\n") < preparation.index("Invoke-Git apply")
    assignments = []
    for name, digest in FROZEN.items():
        assert f"@(${name}, '{digest}')" in gate
        data = name.encode()
        fixture = project_tmp / name
        fixture.write_bytes(data + (b"changed" if name == changed else b""))
        assignments.append(f"${name} = '{fixture.as_posix().replace(chr(39), chr(39) * 2)}'")
        gate = gate.replace(digest, hashlib.sha256(data).hexdigest())
    gate = gate[: gate.index("Invoke-Git apply")]
    script = project_tmp / "phase-c-hash-gate.ps1"
    script.write_text(
        "$ErrorActionPreference = 'Stop'\n" + "\n".join(assignments) + "\n" + gate,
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
    else:
        assert result.returncode != 0
        assert "Frozen SHA-256 mismatch" in result.stderr


def test_candidate_d_hash_matches_addendum() -> None:
    patch = ROOT / ".tmp/wp13/candidate-D.patch"
    if not patch.is_file():
        pytest.skip("ignored WP13 candidate-D.patch is not installed locally")
    assert hashlib.sha256(patch.read_bytes()).hexdigest() == FROZEN["patchD"]

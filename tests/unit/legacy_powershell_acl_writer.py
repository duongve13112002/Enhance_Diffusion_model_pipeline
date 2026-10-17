"""Test-only copy of the PowerShell DACL writers that the native writer replaced (base 2f9b8301).

``b3_cluster_smoke._restrict_windows_file_permissions`` and
``knowledge_curator_pin._restrict_windows_permissions`` ran this exact script, one child per
file. It exists so a real-OS differential can prove the native writer leaves the same security
descriptor. Nothing in ``src`` imports it. One call writes every path in a single child process,
so the cold start is paid once per test module, not once per file.
"""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from pathlib import Path

from tests.unit.legacy_powershell import (
    POWERSHELL_PIPE_ENCODING,
    POWERSHELL_PIPE_ERRORS,
    POWERSHELL_READ_PATH,
    encode_powershell_path,
    trusted_powershell,
    trusted_powershell_environment,
    trusted_powershell_working_directory,
)

# Test-only literal: one bound on the single batched child of a differential module.
LEGACY_WRITE_TIMEOUT_SECONDS = 120.0

# The old per-path script body, with the path line read inside a loop.
_SCRIPT_BODY = (
    "$sid=[Security.Principal.WindowsIdentity]::GetCurrent().User; "
    "$acl=[Security.AccessControl.FileSecurity]::new(); "
    "$acl.SetAccessRuleProtection($true,$false); "
    "$rule=[Security.AccessControl.FileSystemAccessRule]::new("
    "$sid,[Security.AccessControl.FileSystemRights]::FullControl,"
    "[Security.AccessControl.AccessControlType]::Allow); "
    "$acl.AddAccessRule($rule); [System.IO.File]::SetAccessControl($p,$acl)"
)
_BATCH_SCRIPT = (
    "& { $ErrorActionPreference='Stop'; "
    "while ($null -ne ($line=[Console]::In.ReadLine())) { "
    + POWERSHELL_READ_PATH.replace("[Console]::In.ReadLine()", "$line")
    + "; "
    + _SCRIPT_BODY
    + " } }"
)


def write_dacl_via_powershell(paths: Sequence[Path]) -> None:
    """Apply the old protected current-user-only DACL write to every path in one child."""

    subprocess.run(
        [str(trusted_powershell()), "-NoProfile", "-NonInteractive", "-Command", _BATCH_SCRIPT],
        check=True,
        capture_output=True,
        encoding=POWERSHELL_PIPE_ENCODING,
        errors=POWERSHELL_PIPE_ERRORS,
        timeout=LEGACY_WRITE_TIMEOUT_SECONDS,
        input="".join(encode_powershell_path(path) for path in paths),
        env=trusted_powershell_environment(),
        cwd=trusted_powershell_working_directory(),
    )

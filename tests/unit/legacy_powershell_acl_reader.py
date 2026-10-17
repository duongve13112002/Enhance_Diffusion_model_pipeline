"""Test-only copy of the PowerShell ACL reader that the native reader replaced (base 1577dfd3).

It exists so a real-OS differential can prove the native reader returns the same identity and
the same security descriptor content. Nothing in ``src`` imports it.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from image_correction.windows_acl_adapter import (
    POWERSHELL_PIPE_ENCODING,
    POWERSHELL_PIPE_ERRORS,
    POWERSHELL_READ_PATH,
    encode_powershell_path,
    trusted_powershell,
    trusted_powershell_environment,
    trusted_powershell_working_directory,
)

# Test-only bound: a cold PowerShell start on a loaded runner is the reason this reader left src.
LEGACY_PROBE_TIMEOUT_SECONDS = 120.0


def read_windows_security_via_powershell(path: Path) -> tuple[str, str, str]:
    """Return the file SDDL, the current SID and its SDDL spelling, as the old probe did."""

    script = (
        f"& {{ $ErrorActionPreference='Stop'; {POWERSHELL_READ_PATH}; "
        "$identity=[Security.Principal.WindowsIdentity]::GetCurrent(); "
        "(Get-Acl -LiteralPath $p).Sddl; $identity.User.Value; "
        "([Security.AccessControl.RawSecurityDescriptor]::new("
        "'O:'+$identity.User.Value+'D:')).GetSddlForm('Owner').Substring(2) }"
    )
    completed = subprocess.run(
        [str(trusted_powershell()), "-NoProfile", "-NonInteractive", "-Command", script],
        check=True,
        capture_output=True,
        encoding=POWERSHELL_PIPE_ENCODING,
        errors=POWERSHELL_PIPE_ERRORS,
        timeout=LEGACY_PROBE_TIMEOUT_SECONDS,
        input=encode_powershell_path(path),
        env=trusted_powershell_environment(),
        cwd=trusted_powershell_working_directory(),
    )
    lines = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
    assert len(lines) == 3, lines
    return lines[0], lines[1], lines[2]

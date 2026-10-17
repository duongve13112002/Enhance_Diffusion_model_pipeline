"""Test-only copy of the PowerShell ACL reader that the native reader replaced (base 1577dfd3).

It exists so a real-OS differential can prove the native reader returns the same identity and
the same security descriptor content. Nothing in ``src`` imports it. One call reads every path
in a single child process, so the cold start is paid once per test module, not once per file.
"""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from pathlib import Path

from image_correction.windows_acl_adapter import (
    POWERSHELL_PIPE_ENCODING,
    POWERSHELL_PIPE_ERRORS,
    encode_powershell_path,
    trusted_powershell,
    trusted_powershell_environment,
    trusted_powershell_working_directory,
)

# Test-only literal: one bound on the single batched child of a differential module. A cold
# PowerShell start on a loaded runner is why this reader left ``src``; the batch pays it once.
LEGACY_PROBE_TIMEOUT_SECONDS = 120.0

# The old per-path script body, looped over one base64 stdin line per path.
_BATCH_SCRIPT = (
    "& { $ErrorActionPreference='Stop'; "
    "$identity=[Security.Principal.WindowsIdentity]::GetCurrent(); "
    "$token=([Security.AccessControl.RawSecurityDescriptor]::new("
    "'O:'+$identity.User.Value+'D:')).GetSddlForm('Owner').Substring(2); "
    "while ($null -ne ($line=[Console]::In.ReadLine())) { "
    "$p=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($line)); "
    "(Get-Acl -LiteralPath $p).Sddl; $identity.User.Value; $token } }"
)


def read_windows_security_via_powershell(paths: Sequence[Path]) -> list[tuple[str, str, str]]:
    """Return (file SDDL, current SID, its SDDL spelling) per path, as the old probe did."""

    completed = subprocess.run(
        [str(trusted_powershell()), "-NoProfile", "-NonInteractive", "-Command", _BATCH_SCRIPT],
        check=True,
        capture_output=True,
        encoding=POWERSHELL_PIPE_ENCODING,
        errors=POWERSHELL_PIPE_ERRORS,
        timeout=LEGACY_PROBE_TIMEOUT_SECONDS,
        input="".join(encode_powershell_path(path) for path in paths),
        env=trusted_powershell_environment(),
        cwd=trusted_powershell_working_directory(),
    )
    lines = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
    assert len(lines) == 3 * len(paths), lines
    return [(lines[i], lines[i + 1], lines[i + 2]) for i in range(0, len(lines), 3)]

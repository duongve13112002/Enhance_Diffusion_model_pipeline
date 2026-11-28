"""Console-window policy for every process the agent tooling starts (decision 756).

On Windows a console-subsystem child started from a host without a console gets a new visible console, and the
children it starts (cmd.exe, node.exe, the venv launcher's real interpreter) inherit it. `CREATE_NO_WINDOW` gives the
child a console without a window instead, so nothing opens. The flag changes display only: it never touches
stdout/stderr/stdin, the environment, the working directory, the job-object ownership or the PID/creation-time
identity of a process.

Standard library only; loaded by file path because some callers run with `python -B -I` (no script directory on
`sys.path`). Nothing here reads a profile: decision 756 is unconditional and display-only.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping
from typing import Any

NATIVE_WINDOWS = hasattr(
    sys, "getwindowsversion"
)  # read at call time so tests can switch the platform
CREATE_NO_WINDOW = 0x08000000  # protocol-bound: Win32 CreateProcess flag (subprocess.CREATE_NO_WINDOW is Windows-only)
CREATE_NEW_CONSOLE = (
    0x00000010  # protocol-bound: Win32 flag that makes CREATE_NO_WINDOW ineffective
)
DETACHED_PROCESS = 0x00000008  # protocol-bound: Win32 flag that makes CREATE_NO_WINDOW ineffective
CONFLICTING = CREATE_NEW_CONSOLE | DETACHED_PROCESS


def windows_no_window(flags: int = 0, *, windows: bool | None = None) -> int:
    """`flags` with CREATE_NO_WINDOW ORed in on Windows; unchanged elsewhere. A caller that asks for its own console
    (CREATE_NEW_CONSOLE, DETACHED_PROCESS) contradicts the policy: Win32 would ignore the flag silently, so refuse.
    `windows=True` is for code that only ever runs on Windows (the owned-process start path) and must not depend on
    the platform probe; `None` uses this module's probe."""
    if type(flags) is not int or flags < 0:
        raise ValueError("creationflags must be a non-negative integer")
    if not (NATIVE_WINDOWS if windows is None else windows):
        return flags
    if flags & CONFLICTING:
        raise ValueError(
            "CREATE_NEW_CONSOLE and DETACHED_PROCESS cannot be combined with CREATE_NO_WINDOW"
        )
    return flags | CREATE_NO_WINDOW


def with_no_window(options: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """A copy of subprocess keyword options with `creationflags` ORed. Off Windows the copy has no `creationflags`
    key at all: POSIX `Popen` rejects a non-zero value and injected runners in tests stay untouched."""
    result = dict(options or {})
    if NATIVE_WINDOWS:
        result["creationflags"] = windows_no_window(result.get("creationflags", 0))
    return result

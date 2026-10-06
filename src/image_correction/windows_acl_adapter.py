"""Native Windows ACL executable authority, independent of ambient search paths."""

from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

# Protocol-bound Win32 UTF-16 path ceiling and DLL system-directory search flag.
_PATH_CHARACTERS = 32768
_LOAD_LIBRARY_SEARCH_SYSTEM32 = 0x00000800


def _system_directory() -> Path:
    if sys.platform != "win32":
        raise ValueError("Windows ACL adapter is unavailable.")
    kernel = ctypes.WinDLL(
        "kernel32.dll", use_last_error=True, winmode=_LOAD_LIBRARY_SEARCH_SYSTEM32
    )
    query = kernel.GetSystemDirectoryW
    query.argtypes = [ctypes.c_wchar_p, ctypes.c_uint]
    query.restype = ctypes.c_uint
    buffer = ctypes.create_unicode_buffer(_PATH_CHARACTERS)
    length = query(buffer, len(buffer))
    if length == 0 or length >= len(buffer):
        raise ValueError("Windows system directory is unavailable.")
    return Path(buffer.value)


def trusted_powershell() -> Path:
    """Return only the existing, unredirected OS-native PowerShell executable.

    GetSystemDirectoryW is the authority. Environment, cwd, PATH, registry and
    optional PowerShell installations cannot supply a credential-permission tool.
    """
    system = _system_directory()
    if not system.is_absolute():
        raise ValueError("Windows system directory is invalid.")
    executable = system / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if not executable.is_file() or executable.resolve(strict=True) != executable:
        raise ValueError("Windows ACL adapter is unavailable.")
    # Safety-bound: even an inward link/junction is not native executable authority.
    for component in (system, *executable.relative_to(system).parents):
        path = component if component == system else system / component
        if path.is_symlink() or path.is_junction():
            raise ValueError("Windows ACL adapter is redirected.")
    if executable.is_symlink() or executable.is_junction():
        raise ValueError("Windows ACL adapter is redirected.")
    return executable


def trusted_powershell_working_directory() -> Path:
    """Keep native child cwd under the same validated executable authority."""
    return trusted_powershell().parent


def trusted_powershell_environment() -> dict[str, str]:
    """Isolate native module authority; retain only caller-owned scratch locations.

    Safety-bound allowlist: no inherited module, profile, PATH or OS-root value
    may redirect the credential-permission tool. TEMP/TMP do not resolve modules.
    """
    executable = trusted_powershell()
    # Windows PowerShell prepends the Program Files module directory when this
    # value exactly spells its default Modules path. An explicit trailing dot
    # resolves to the same system directory while suppressing that expansion.
    modules = str(executable.parent / "Modules") + os.sep + "."
    environment = {
        "SystemRoot": str(executable.parents[3]),
        "PSModulePath": modules,
    }
    for name in ("TEMP", "TMP"):
        if name in os.environ:
            environment[name] = os.environ[name]
    return environment

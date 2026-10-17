"""Test-only trusted-PowerShell helpers that the native DACL writer and reader replaced.

They moved here verbatim from ``image_correction.windows_acl_adapter`` (base 2f9b8301) so the
real-OS differentials can run the old PowerShell reader and writers next to the native ones.
Nothing in ``src`` imports this module and nothing in ``src`` starts PowerShell any more.
"""

from __future__ import annotations

import base64
import ctypes
import os
import sys
from pathlib import Path

# Test-only literals (moved with the helpers).
_PATH_CHARACTERS = 32768
_LOAD_LIBRARY_SEARCH_SYSTEM32 = 0x00000800
# The old writers' bound on a hung child; the cold start exceeded 5 seconds on a loaded CI
# runner, which is why the writers left ``src``.
POWERSHELL_DACL_WRITE_TIMEOUT_SECONDS = 30.0

# Framing between a test and its own native PowerShell scripts.
# A path travels on stdin as one ASCII line holding the base64 of its UTF-8 bytes, and
# both pipe ends use this explicit codec. ASCII decodes identically under every ANSI and
# OEM code page, so neither Python's ANSI default nor the child's console input code
# page (OEM 437 on a runner without a console) can change a path in transit.
POWERSHELL_PIPE_ENCODING = "ascii"
# The input line is ASCII by construction. Replies are validated structurally (an SDDL
# and a SID), so a replacement character in a localized diagnostic can only fail a
# match, never forge one, and it cannot turn a successful run into a decode crash.
POWERSHELL_PIPE_ERRORS = "replace"
# Script fragment that reverses ``encode_powershell_path`` into ``$p``. It is ASCII-only,
# and a missing or malformed line makes the script fail instead of targeting another path.
POWERSHELL_READ_PATH = (
    "$p=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([Console]::In.ReadLine()))"
)


def encode_powershell_path(path: str | os.PathLike[str]) -> str:
    """Return the code-page-independent stdin line that carries ``path`` to PowerShell.

    Raises ``ValueError`` for a non-text path and ``UnicodeEncodeError`` (also a
    ``ValueError``) for text with no UTF-8 form, such as a lone surrogate, so an
    unencodable path fails closed instead of reaching the child in a changed form.
    """
    text = os.fspath(path)
    if not isinstance(text, str):
        raise ValueError("A PowerShell path must be text.")
    return base64.b64encode(text.encode("utf-8")).decode("ascii") + "\n"


def _system_directory() -> Path:
    if sys.platform != "win32":
        raise ValueError("Windows ACL adapter is unavailable.")
    kernel = ctypes.WinDLL(  # type: ignore[attr-defined,unused-ignore]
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
    # Even an inward link/junction is not native executable authority.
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

    Allowlist: no inherited module, profile, PATH or OS-root value may redirect the
    credential-permission tool. TEMP/TMP do not resolve modules.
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

"""Native Windows ACL authority: in-process Win32 reads and the trusted PowerShell writer tool.

Reading a file's security and the current identity goes straight through ``ctypes`` to the
OS (no child process, environment, PATH or working directory). The PowerShell helpers
below remain only for the DACL *writers* (the B3 launcher and the curator PIN file).
"""

from __future__ import annotations

import base64
import ctypes
import os
import sys
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

# Protocol-bound Win32 UTF-16 path ceiling and DLL system-directory search flag.
_PATH_CHARACTERS = 32768
_LOAD_LIBRARY_SEARCH_SYSTEM32 = 0x00000800

# Safety-bound, not a user setting: it only stops a hung fail-closed PowerShell DACL write
# (the B3 launcher and the curator PIN provisioner). PowerShell's cold start exceeded 5
# seconds on a loaded CI runner, so a healthy host answers well inside it. The read path
# no longer starts a process and has no timeout.
POWERSHELL_DACL_WRITE_TIMEOUT_SECONDS = 30.0

# Fixed refusal text: no path, account, SID or Win32 code ever reaches an exception message.
_ACL_REFUSED = "Secret ACL could not be verified."
_ACL_UNAVAILABLE = "Windows ACL adapter is unavailable."
# Protocol-bound Win32 constants (ABI values, not choices).
_SE_FILE_OBJECT = 1
_OWNER_SECURITY_INFORMATION = 0x00000001
_GROUP_SECURITY_INFORMATION = 0x00000002
_DACL_SECURITY_INFORMATION = 0x00000004
# Exactly owner, group and DACL: the SACL needs SeSecurityPrivilege and is never policy input.
_FILE_SECURITY_INFORMATION = (
    _OWNER_SECURITY_INFORMATION | _GROUP_SECURITY_INFORMATION | _DACL_SECURITY_INFORMATION
)
_SDDL_REVISION_1 = 1
_SECURITY_DESCRIPTOR_REVISION = 1
_TOKEN_QUERY = 0x0008
_TOKEN_USER_CLASS = 1
_ERROR_INSUFFICIENT_BUFFER = 122
# Protocol-bound buffer sizes. An absolute SECURITY_DESCRIPTOR is 40 bytes on x64. A
# TOKEN_USER is a 16-byte structure plus a SID of at most 68 bytes. An ACL is addressed
# with 16 bits (65535 bytes) and one SDDL character costs well under one byte of ACL, so
# 2**20 characters is a sanity cap far above any real descriptor.
_SECURITY_DESCRIPTOR_BYTES = 64
_TOKEN_USER_MAX_BYTES = 256
_MAX_SDDL_CHARACTERS = 1 << 20

# Declarative Win32 signatures, defined on every platform so Linux can test the table.
# Every handle, pointer and size-of-pointer value is ``c_void_p`` (a ``c_ulong`` is 32-bit
# on Windows and would truncate a 64-bit pointer).
_KINDS: dict[str, Any] = {
    "void_p": ctypes.c_void_p,
    "wstr": ctypes.c_wchar_p,
    "int": ctypes.c_int,
    "uint32": ctypes.c_uint32,
    "void_pp": ctypes.POINTER(ctypes.c_void_p),
    "uint32_p": ctypes.POINTER(ctypes.c_uint32),
}
_SIGNATURES: dict[str, tuple[str, tuple[str, ...], str]] = {
    # DWORD error code (0 = success), not GetLastError.
    "GetNamedSecurityInfoW": (
        "advapi32",
        ("wstr", "int", "uint32", "void_pp", "void_pp", "void_pp", "void_pp", "void_pp"),
        "uint32",
    ),
    "ConvertSecurityDescriptorToStringSecurityDescriptorW": (
        "advapi32",
        ("void_p", "uint32", "uint32", "void_pp", "uint32_p"),
        "int",
    ),
    "ConvertSidToStringSidW": ("advapi32", ("void_p", "void_pp"), "int"),
    "OpenProcessToken": ("advapi32", ("void_p", "uint32", "void_pp"), "int"),
    "GetTokenInformation": (
        "advapi32",
        ("void_p", "int", "void_p", "uint32", "uint32_p"),
        "int",
    ),
    "InitializeSecurityDescriptor": ("advapi32", ("void_p", "uint32"), "int"),
    "SetSecurityDescriptorOwner": ("advapi32", ("void_p", "void_p", "int"), "int"),
    "GetCurrentProcess": ("kernel32", (), "void_p"),
    "CloseHandle": ("kernel32", ("void_p",), "int"),
    # NULL on success, the handle on failure.
    "LocalFree": ("kernel32", ("void_p",), "void_p"),
}
_NATIVE_FAILURES = (
    ValueError,
    OSError,
    TypeError,
    OverflowError,
    AttributeError,
    ctypes.ArgumentError,
)
_BIND_LOCK = threading.Lock()
_BOUND: dict[str, Any] | None = None


class _SidAndAttributes(ctypes.Structure):
    """``TOKEN_USER`` is one ``SID_AND_ATTRIBUTES``; ``sid`` points into the caller's buffer."""

    _fields_ = [("sid", ctypes.c_void_p), ("attributes", ctypes.c_uint32)]


def _functions() -> Mapping[str, Any]:
    """Return the configured Win32 functions, binding them once under a lock."""

    global _BOUND
    if sys.platform != "win32":
        raise ValueError(_ACL_UNAVAILABLE)
    with _BIND_LOCK:
        if _BOUND is None:
            libraries = {
                name: ctypes.WinDLL(
                    f"{name}.dll", use_last_error=True, winmode=_LOAD_LIBRARY_SEARCH_SYSTEM32
                )
                for name in ("advapi32", "kernel32")
            }
            bound: dict[str, Any] = {}
            for name, (library, arguments, result) in _SIGNATURES.items():
                function = getattr(libraries[library], name)
                function.argtypes = [_KINDS[kind] for kind in arguments]
                function.restype = _KINDS[result]
                bound[name] = function
            _BOUND = bound
        return _BOUND


def _last_error() -> int:
    if sys.platform != "win32":
        raise ValueError(_ACL_UNAVAILABLE)
    return ctypes.get_last_error()


def _refusal() -> ValueError:
    return ValueError(_ACL_REFUSED)


def _release(functions: Mapping[str, Any], pointer: Any) -> bool:
    """LocalFree one root allocation exactly once; True when it was freed (or absent)."""

    address = pointer.value
    pointer.value = None
    if not address:
        return True
    return not functions["LocalFree"](address)


def _descriptor_text(functions: Mapping[str, Any], descriptor: Any, information: int) -> str:
    text = ctypes.c_void_p()
    length = ctypes.c_uint32(0)
    if not functions["ConvertSecurityDescriptorToStringSecurityDescriptorW"](
        descriptor, _SDDL_REVISION_1, information, ctypes.byref(text), ctypes.byref(length)
    ):
        raise _refusal()
    try:
        if not text.value or not 1 < length.value <= _MAX_SDDL_CHARACTERS:
            raise _refusal()
        value = ctypes.wstring_at(text.value)
        # The reported size is only an upper bound: measured 510 for a 489-character file SDDL
        # and exactly 48 for a 48-character owner-only one, so it neither counts the
        # terminator reliably nor equals the length. The string must not exceed it. SDDL is
        # ASCII except for string literals inside a callback ACE condition (the OS emits
        # ``(@USER.Title == "Über")`` as is); such a descriptor is refused by design, because
        # the grammar is not widened for text it cannot constrain.
        if len(value) > length.value or not value.isascii() or not value.isprintable():
            raise _refusal()
    finally:
        released = _release(functions, text)
    if not released:
        raise _refusal()
    return value


def _file_sddl(functions: Mapping[str, Any], path: str) -> str:
    owner, group, dacl, sacl, descriptor = (ctypes.c_void_p() for _ in range(5))
    status = functions["GetNamedSecurityInfoW"](
        path,
        _SE_FILE_OBJECT,
        _FILE_SECURITY_INFORMATION,
        ctypes.byref(owner),
        ctypes.byref(group),
        ctypes.byref(dacl),
        ctypes.byref(sacl),
        ctypes.byref(descriptor),
    )
    if status != 0:
        raise _refusal()
    # Only the descriptor is a root allocation: owner, group and DACL point inside it.
    try:
        if not descriptor.value:
            raise _refusal()
        value = _descriptor_text(functions, descriptor.value, _FILE_SECURITY_INFORMATION)
    finally:
        released = _release(functions, descriptor)
    if not released:
        raise _refusal()
    return value


def _sid_text(functions: Mapping[str, Any], sid: int) -> str:
    text = ctypes.c_void_p()
    if not functions["ConvertSidToStringSidW"](sid, ctypes.byref(text)):
        raise _refusal()
    try:
        if not text.value:
            raise _refusal()
        value = ctypes.wstring_at(text.value)
        if not value or not value.isascii() or not value.isprintable():
            raise _refusal()
    finally:
        released = _release(functions, text)
    if not released:
        raise _refusal()
    return value


def _owner_spelling(functions: Mapping[str, Any], sid: int) -> str:
    """Spell ``sid`` the way the OS spells an owner in SDDL (an alias or the canonical SID)."""

    descriptor = ctypes.create_string_buffer(_SECURITY_DESCRIPTOR_BYTES)
    if not functions["InitializeSecurityDescriptor"](descriptor, _SECURITY_DESCRIPTOR_REVISION):
        raise _refusal()
    # The owner SID is referenced, not copied: it stays alive in the caller's token buffer.
    if not functions["SetSecurityDescriptorOwner"](descriptor, sid, 0):
        raise _refusal()
    spelled = _descriptor_text(functions, descriptor, _OWNER_SECURITY_INFORMATION)
    if not spelled.startswith("O:") or len(spelled) < 3:
        raise _refusal()
    return spelled[2:]


def _current_identity(functions: Mapping[str, Any]) -> tuple[str, str]:
    # The process token, not a thread's impersonation token: the service is the principal.
    token = ctypes.c_void_p()
    if not functions["OpenProcessToken"](
        functions["GetCurrentProcess"](), _TOKEN_QUERY, ctypes.byref(token)
    ):
        raise _refusal()
    try:
        if not token.value:
            raise _refusal()
        size = ctypes.c_uint32(0)
        if functions["GetTokenInformation"](
            token.value, _TOKEN_USER_CLASS, None, 0, ctypes.byref(size)
        ):
            raise _refusal()
        if (
            _last_error() != _ERROR_INSUFFICIENT_BUFFER
            or not ctypes.sizeof(_SidAndAttributes) < size.value <= _TOKEN_USER_MAX_BYTES
        ):
            raise _refusal()
        buffer = ctypes.create_string_buffer(size.value)
        needed = ctypes.c_uint32(0)
        if (
            not functions["GetTokenInformation"](
                token.value, _TOKEN_USER_CLASS, buffer, size.value, ctypes.byref(needed)
            )
            or needed.value > size.value
        ):
            raise _refusal()
        sid = _SidAndAttributes.from_buffer(buffer).sid
        if not sid:
            raise _refusal()
        identity = _sid_text(functions, sid), _owner_spelling(functions, sid)
    finally:
        address = token.value
        token.value = None
        closed = not address or bool(functions["CloseHandle"](address))
    if not closed:
        raise _refusal()
    return identity


def read_file_sddl(path: str | os.PathLike[str]) -> str:
    """Return the OWNER, GROUP and DACL of ``path`` as SDDL, read in-process from the OS.

    Every failure, including any ``ctypes`` exception, is the same fixed ``ValueError``.
    """

    value = ""
    failed = False
    try:
        text = os.fspath(path)
        if not isinstance(text, str) or not text or "\x00" in text:
            raise _refusal()
        value = _file_sddl(_functions(), text)
    except _NATIVE_FAILURES:
        failed = True
    if failed:
        raise _refusal()
    return value


def read_current_identity() -> tuple[str, str]:
    """Return the process user's canonical SID and its OS SDDL spelling (alias or the SID)."""

    identity = ("", "")
    failed = False
    try:
        identity = _current_identity(_functions())
    except _NATIVE_FAILURES:
        failed = True
    if failed:
        raise _refusal()
    return identity


# Protocol-bound framing between this project and its own native PowerShell scripts.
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

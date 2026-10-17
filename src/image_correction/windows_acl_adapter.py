"""Native Windows ACL authority: in-process Win32 reads and the current-user DACL writer.

Reading a file's security and the current identity, and replacing a file's DACL with a
protected current-user-only one, go straight through ``ctypes`` to the OS: no child process,
environment, PATH or working directory, and no dependency beyond the standard library.
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import sys
import threading
from collections.abc import Iterator, Mapping
from typing import Any

# Protocol-bound DLL system-directory search flag.
_LOAD_LIBRARY_SEARCH_SYSTEM32 = 0x00000800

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

# Writer constants. Protocol-bound Win32 ABI values: the DACL is replaced and protected from
# inheritance; the owner, group and SACL bits are never part of a write. ACL_REVISION and the
# ACL layout: an 8-byte header plus, per access-allowed ACE, an 8-byte fixed part and the SID
# (the 12-byte ACCESS_ALLOWED_ACE minus its SidStart DWORD), DWORD aligned. A SID is 8 bytes
# plus 4 per sub-authority, at most 15 of them.
_PROTECTED_DACL_SECURITY_INFORMATION = 0x80000000
_ACL_REVISION = 2
_ACL_HEADER_BYTES = 8
_ACE_FIXED_BYTES = 8
_SID_MIN_BYTES = 8
_SID_MAX_BYTES = 68
# Open for exactly the rights a DACL write and its check need, with every sharing mode so an
# idle reader cannot make the write fail (a handle without data access takes no part in
# sharing checks), and without following a reparse point on the final path component.
_READ_CONTROL = 0x00020000
_WRITE_DAC = 0x00040000
_FILE_READ_ATTRIBUTES = 0x00000080
_FILE_SHARE_ALL = 0x00000007
_OPEN_EXISTING = 3
_FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
_FILE_ATTRIBUTE_DIRECTORY = 0x00000010
_FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400
# A failed CreateFileW is INVALID_HANDLE_VALUE, read back through c_void_p as all bits set.
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
# Safety-bound policy, not a choice: the owner of a secret file gets full control of it
# (FILE_ALL_ACCESS, spelled ``FA``), no inheritance flags, and nobody else gets anything.
_FILE_ALL_ACCESS = 0x001F01FF
_NO_ACE_FLAGS = 0
# The two DACL flag spellings the OS reports for the protected DACL this writer produces.
_WRITTEN_DACL_FLAGS = ("P", "PAI")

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
    # Writer. SetSecurityInfo returns the DWORD error code (0 = success); the others are BOOL.
    # CreateFileW returns the handle, or INVALID_HANDLE_VALUE as an all-bits-set address.
    "SetSecurityInfo": (
        "advapi32",
        ("void_p", "int", "uint32", "void_p", "void_p", "void_p", "void_p"),
        "uint32",
    ),
    "IsValidSid": ("advapi32", ("void_p",), "int"),
    "GetLengthSid": ("advapi32", ("void_p",), "uint32"),
    "InitializeAcl": ("advapi32", ("void_p", "uint32", "uint32"), "int"),
    "AddAccessAllowedAceEx": (
        "advapi32",
        ("void_p", "uint32", "uint32", "uint32", "void_p"),
        "int",
    ),
    "CreateFileW": (
        "kernel32",
        ("wstr", "uint32", "uint32", "void_p", "uint32", "uint32", "void_p"),
        "void_p",
    ),
    "GetFileInformationByHandle": ("kernel32", ("void_p", "void_p"), "int"),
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


class _ByHandleFileInformation(ctypes.Structure):
    """``BY_HANDLE_FILE_INFORMATION``: 13 DWORDs, each FILETIME being two of them."""

    _fields_ = [
        ("attributes", ctypes.c_uint32),
        ("times", ctypes.c_uint32 * 6),
        ("volume_serial", ctypes.c_uint32),
        ("size_high", ctypes.c_uint32),
        ("size_low", ctypes.c_uint32),
        ("links", ctypes.c_uint32),
        ("index_high", ctypes.c_uint32),
        ("index_low", ctypes.c_uint32),
    ]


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


@contextlib.contextmanager
def _process_user_sid(functions: Mapping[str, Any]) -> Iterator[int]:
    """Yield the process-token user's SID address; it lives only inside the ``with`` block.

    The SID points into a token buffer that stays alive until the block ends, and the token
    handle is closed exactly once afterwards (a failed close is a refusal).
    """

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
        yield sid
    finally:
        address = token.value
        token.value = None
        closed = not address or bool(functions["CloseHandle"](address))
    if not closed:
        raise _refusal()


def _current_identity(functions: Mapping[str, Any]) -> tuple[str, str]:
    with _process_user_sid(functions) as sid:
        return _sid_text(functions, sid), _owner_spelling(functions, sid)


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


def _sddl_token_is_plain(token: str) -> bool:
    """A SID or alias spelling is ASCII letters, digits and hyphens: no SDDL structure."""

    return bool(token) and token.isascii() and token.replace("-", "").isalnum()


def _written_dacl_is_exact(sddl: str, sid: str, token: str) -> bool:
    """True only for ``O:..G:..D:`` + ``P``/``PAI`` + exactly one full-control allow ACE.

    The ACE trustee is the current SID or the alias the OS derived for it. This is stricter
    than the loader's allowlist, which would also accept an extra ``SY`` or ``BA`` ACE.
    """

    if not (_sddl_token_is_plain(sid) and _sddl_token_is_plain(token)):
        return False
    head, marker, dacl = sddl.partition("D:")
    if not marker or "D:" in dacl or not head.startswith("O:") or head.find("G:", 2) < 3:
        return False
    return dacl in {
        f"{flags}(A;;FA;;;{trustee})" for flags in _WRITTEN_DACL_FLAGS for trustee in (sid, token)
    }


def _build_current_user_dacl(functions: Mapping[str, Any], sid: int) -> Any:
    """Return a DWORD-aligned ACL buffer holding one full-control allow ACE for ``sid``."""

    if not functions["IsValidSid"](sid):
        raise _refusal()
    length = functions["GetLengthSid"](sid)
    if not _SID_MIN_BYTES <= length <= _SID_MAX_BYTES:
        raise _refusal()
    size = (_ACL_HEADER_BYTES + _ACE_FIXED_BYTES + length + 3) & ~3
    acl = ctypes.create_string_buffer(size)
    if not functions["InitializeAcl"](acl, size, _ACL_REVISION):
        raise _refusal()
    # AddAccessAllowedAceEx copies the SID bytes, so the ACL does not reference the token.
    if not functions["AddAccessAllowedAceEx"](
        acl, _ACL_REVISION, _NO_ACE_FLAGS, _FILE_ALL_ACCESS, sid
    ):
        raise _refusal()
    return acl


def _require_plain_file(functions: Mapping[str, Any], handle: int) -> None:
    """Refuse unless the opened object is a regular file with exactly one name."""

    information = _ByHandleFileInformation()
    if not functions["GetFileInformationByHandle"](handle, ctypes.byref(information)):
        raise _refusal()
    if (
        information.attributes & (_FILE_ATTRIBUTE_DIRECTORY | _FILE_ATTRIBUTE_REPARSE_POINT)
        or information.links != 1
    ):
        raise _refusal()


def _write_current_user_dacl(functions: Mapping[str, Any], path: str, sid: int) -> None:
    acl = _build_current_user_dacl(functions, sid)
    handle = functions["CreateFileW"](
        path,
        _READ_CONTROL | _WRITE_DAC | _FILE_READ_ATTRIBUTES,
        _FILE_SHARE_ALL,
        None,
        _OPEN_EXISTING,
        _FILE_FLAG_OPEN_REPARSE_POINT,
        None,
    )
    if handle in (None, 0, _INVALID_HANDLE_VALUE):
        raise _refusal()
    try:
        _require_plain_file(functions, handle)
        # No owner, group or SACL: the owner stays as the OS assigned it (an elevated
        # administrator's files are owned by BUILTIN\Administrators) and the loader decides
        # whether that owner is acceptable. The DWORD result is an error code, 0 = success.
        status = functions["SetSecurityInfo"](
            handle,
            _SE_FILE_OBJECT,
            _DACL_SECURITY_INFORMATION | _PROTECTED_DACL_SECURITY_INFORMATION,
            None,
            None,
            acl,
            None,
        )
        if status != 0:
            raise _refusal()
        # Success is never a status code alone: read the descriptor back through the same
        # native reader the loader uses, while the handle is still held.
        sid_text, token = _current_identity(functions)
        if not _written_dacl_is_exact(_file_sddl(functions, path), sid_text, token):
            raise _refusal()
    finally:
        closed = bool(functions["CloseHandle"](handle))
    if not closed:
        raise _refusal()


def restrict_file_to_current_user(path: str | os.PathLike[str]) -> None:
    """Replace the DACL of the regular file ``path`` with a protected current-user-only one.

    Windows only; elsewhere ``ValueError("Windows ACL adapter is unavailable.")``. Every
    other failure, including any ``ctypes`` exception, is the same fixed ``ValueError``.
    """

    if sys.platform != "win32":
        raise ValueError(_ACL_UNAVAILABLE)
    failed = False
    try:
        text = os.fspath(path)
        if not isinstance(text, str) or not text or "\x00" in text:
            raise _refusal()
        functions = _functions()
        with _process_user_sid(functions) as sid:
            _write_current_user_dacl(functions, text, sid)
    except _NATIVE_FAILURES:
        failed = True
    if failed:
        raise _refusal()

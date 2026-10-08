"""Ownership-bound E3 removal; unsupported shared namespaces are retained.

Win32 ABI and sharing evidence is recorded in the E3 fix 6 task. No pathname
deletion fallback is permitted. A keeper prevents file-ID reuse until teardown.
"""

from __future__ import annotations

import ctypes
import importlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol, cast

# Protocol-bound Win32 constants, not deployment choices.
DELETE = 0x00010000
SHARE_READ_WRITE = 0x00000003
SHARE_ALL = 0x00000007
OPEN_EXISTING = 3
OPEN_REPARSE_POINT = 0x00200000
FILE_ID_INFO = 18
FILE_DISPOSITION_INFO = 4
MISSING_ERRORS = frozenset({2, 3})  # ERROR_FILE_NOT_FOUND / ERROR_PATH_NOT_FOUND.


class FileIdInfo(ctypes.Structure):
    _fields_ = [("volume", ctypes.c_uint64), ("file_id", ctypes.c_ubyte * 16)]


class FileDispositionInfo(ctypes.Structure):
    _fields_ = [("delete_file", ctypes.c_ubyte)]  # BOOLEAN, not Win32 BOOL.


Identity = tuple[int, bytes]


class WindowsApi(Protocol):
    def open(self, path: Path, access: int, share: int) -> int: ...
    def descriptor_handle(self, descriptor: int) -> int: ...
    def identity(self, handle: int) -> Identity: ...
    def delete(self, handle: int) -> None: ...
    def close(self, handle: int) -> None: ...


class NativeWindowsApi:
    def __init__(self) -> None:
        # Explicit pointer-width HANDLE and 32-bit DWORD/BOOL even on 64-bit hosts.
        self.win: Any = ctypes  # Typeshed exposes these names only on Windows.
        self.kernel: Any = self.win.WinDLL("kernel32", use_last_error=True)
        self.kernel.CreateFileW.argtypes = [
            ctypes.c_wchar_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_void_p,
        ]
        self.kernel.CreateFileW.restype = ctypes.c_void_p
        for name in ("GetFileInformationByHandleEx", "SetFileInformationByHandle"):
            function = getattr(self.kernel, name)
            function.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
            function.restype = ctypes.c_int32
        self.kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        self.kernel.CloseHandle.restype = ctypes.c_int32

    def open(self, path: Path, access: int, share: int) -> int:
        handle = self.kernel.CreateFileW(
            str(path), access, share, None, OPEN_EXISTING, OPEN_REPARSE_POINT, None
        )
        if handle == ctypes.c_void_p(-1).value:
            raise self.win.WinError(self.win.get_last_error())
        return int(handle)

    def descriptor_handle(self, descriptor: int) -> int:
        msvcrt: Any = importlib.import_module("msvcrt")
        return int(msvcrt.get_osfhandle(descriptor))

    def identity(self, handle: int) -> Identity:
        info = FileIdInfo()
        if not self.kernel.GetFileInformationByHandleEx(
            handle, FILE_ID_INFO, ctypes.byref(info), ctypes.sizeof(info)
        ):
            raise self.win.WinError(self.win.get_last_error())
        return info.volume, bytes(info.file_id)

    def delete(self, handle: int) -> None:
        disposition = FileDispositionInfo(1)
        if not self.kernel.SetFileInformationByHandle(
            handle, FILE_DISPOSITION_INFO, ctypes.byref(disposition), ctypes.sizeof(disposition)
        ):
            raise self.win.WinError(self.win.get_last_error())

    def close(self, handle: int) -> None:
        if not self.kernel.CloseHandle(handle):
            raise self.win.WinError(self.win.get_last_error())


@dataclass(frozen=True)
class Removal:
    status: Literal["deleted", "missing", "retained"]
    reason: str = ""


def append_cleanup_errors(primary: BaseException, errors: list[BaseException]) -> None:
    """Preserve nested owner order, including metadata already on the first error."""
    classes = list(getattr(primary, "e3_cleanup_errors", ()))
    retained = list(getattr(primary, "e3_retained_files", ()))
    handles = list(getattr(primary, "e3_retained_handles", ()))
    for error in errors:
        classes.append(type(error).__name__)
        classes.extend(getattr(error, "e3_cleanup_errors", ()))
        retained.extend(getattr(error, "e3_retained_files", ()))
        handles.extend(getattr(error, "e3_retained_handles", ()))
    cast(Any, primary).e3_cleanup_errors = tuple(classes)
    cast(Any, primary).e3_retained_files = tuple(retained)
    cast(Any, primary).e3_retained_handles = tuple(handles)


class FileOwner(Protocol):
    supports_removal: bool

    def capture(self, descriptor: int, path: Path) -> None: ...
    def remove(self, path: Path) -> Removal: ...
    def close(self) -> None: ...


class CleanupUnsupportedError(RuntimeError):
    """Fixed, non-sensitive diagnostic for unavailable platform authority."""


@dataclass
class OwnedHandle:
    handle: int
    path: Path
    role: Literal["keeper", "delete"]
    state: Literal["owned", "released", "uncertain"] = "owned"


# Strong references survive context unwind. Uncertain numeric handles must never
# be retried: an interrupted successful close may have allowed handle reuse.
RETAINED_OWNERS: list[WindowsFileOwner] = []


class WindowsFileOwner:
    supports_removal = True

    def __init__(self, api: WindowsApi | None = None) -> None:
        self.api = api if api is not None else NativeWindowsApi()
        self.keeper: int | None = None
        self.created_identity: Identity | None = None
        self.handles: list[OwnedHandle] = []

    def _retain(self, error: BaseException, owned: OwnedHandle) -> None:
        if not any(owner is self for owner in RETAINED_OWNERS):
            RETAINED_OWNERS.append(self)
        cast(Any, error).e3_retained_handles = (
            *getattr(error, "e3_retained_handles", ()),
            {
                "path": owned.path.as_posix(),
                "role": owned.role,
                "state": owned.state,
                "reason": "handle_release_unestablished",
            },
        )

    def _close_handle(self, owned: OwnedHandle) -> None:
        if owned.state != "owned":
            return
        # Mark uncertainty before calling out; only a successful return proves
        # release. Even an after-release exception leaves retry authority absent.
        try:
            owned.state = "uncertain"
            self.api.close(owned.handle)
            owned.state = "released"
        except BaseException as error:
            self._retain(error, owned)
            raise

    def capture(self, descriptor: int, path: Path) -> None:
        # The original descriptor is still open: IDs cannot be recycled here.
        self.keeper = self.api.open(path, 0, SHARE_ALL)
        self.handles.append(OwnedHandle(self.keeper, path, "keeper"))
        created = self.api.identity(self.api.descriptor_handle(descriptor))
        if self.api.identity(self.keeper) != created:
            raise RuntimeError("owned evaluation profile identity changed; retained")
        self.created_identity = created

    def remove(self, path: Path) -> Removal:
        if self.keeper is None or self.created_identity is None:
            return Removal("retained", "ownership_binding_unavailable")
        if not any(h.role == "keeper" and h.state == "owned" for h in self.handles):
            return Removal("retained", "keeper_liveness_unestablished")
        try:
            # Excludes replacement from this open through disposition and close.
            handle = self.api.open(path, DELETE, SHARE_READ_WRITE)
        except OSError as error:
            if getattr(error, "winerror", None) in MISSING_ERRORS:
                return Removal("missing")
            raise
        owned = OwnedHandle(handle, path, "delete")
        self.handles.append(owned)
        primary: BaseException | None = None
        try:
            if self.api.identity(handle) != self.created_identity:
                return Removal("retained", "identity_mismatch")
            self.api.delete(handle)
            return Removal("deleted")
        except BaseException as error:
            primary = error
            raise
        finally:
            try:
                self._close_handle(owned)
            except BaseException as error:
                if primary is None:
                    raise
                append_cleanup_errors(primary, [error])

    def close(self) -> None:
        errors: list[BaseException] = []
        for owned in self.handles:
            try:
                self._close_handle(owned)
            except BaseException as error:
                errors.append(error)
            if owned.role == "keeper" and owned.state == "released":
                self.keeper = None
        if errors:
            append_cleanup_errors(errors[0], errors[1:])
            raise errors[0]


class RetainingFileOwner:
    """POSIX/other shared final namespace has no exclusive directory-fd binding.

    An fstatat/unlinkat pair alone cannot exclude name replacement. Until staging
    uses an enforced run-private directory, refuse removal of both shared names.
    """

    supports_removal = False

    def capture(self, descriptor: int, path: Path) -> None:
        os.fstat(descriptor)  # Validate that the acquisition still owns a live fd.

    def remove(self, path: Path) -> Removal:
        return Removal("retained", "shared_namespace_binding_unavailable")

    def close(self) -> None:
        return None  # This adapter acquires no additional handle.


def file_owner() -> FileOwner:
    """Platform selection lives here, never in the shared E3 transaction."""
    return WindowsFileOwner() if os.name == "nt" else RetainingFileOwner()


def require_removal_support(owner: FileOwner) -> None:
    if not owner.supports_removal:
        raise CleanupUnsupportedError(
            "E3 live cleanup unsupported: shared_namespace_binding_unavailable"
        )

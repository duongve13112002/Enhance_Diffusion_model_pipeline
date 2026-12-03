"""Non-blocking OS file locks shared by the GPU lease, its ledger and store instance locks.

Every lock covers byte 0 of a lock file and is taken without blocking:

* **Exclusive** (Windows ``msvcrt.locking(fd, LK_NBLCK, 1)``, Linux ``flock(LOCK_EX | LOCK_NB)``)
  uses the same per-GPU file across marker versions, so all exclusive holders exclude each other.
* **Shared** (Windows ``LockFileEx`` without ``LOCKFILE_EXCLUSIVE_LOCK``, Linux
  ``flock(LOCK_SH | LOCK_NB)``) lets several holders coexist while refusing any exclusive
  holder. ``msvcrt`` has no shared mode (Microsoft ``_locking``: "``_LK_NBRLCK`` Same as
  ``_LK_NBLCK``"), hence the direct Win32 call. Microsoft ``LockFileEx``: "Shared locks can
  overlap a locked region provided locks held on that region are shared locks"; a Windows 11
  experiment (task file, B2 research evidence) showed a shared lock refusing ``msvcrt``
  ``LK_NBLCK`` and admitting a second shared lock.

Both platforms conflict across separate opens, including two opens in one process, and the
OS drops a lock when its owner closes the descriptor or dies (Windows "depends upon available
system resources", so a dead holder may look alive for a moment: the safe direction). A lock
is never converted between modes (``flock(2)``: conversion "is not guaranteed to be atomic").
"""

from __future__ import annotations

import ctypes
import errno
import os
import sys
from pathlib import Path

# Protocol-bound: errno values the OS lock APIs use for "held by another holder".
HELD_ERRNOS = frozenset(
    {
        errno.EACCES,
        errno.EAGAIN,
        getattr(errno, "EWOULDBLOCK", errno.EAGAIN),
        getattr(errno, "EDEADLOCK", errno.EDEADLK),
    }
)
# Protocol-bound: Win32 ``ERROR_LOCK_VIOLATION``, returned by ``LockFileEx`` with
# ``LOCKFILE_FAIL_IMMEDIATELY`` when the range is held (observed in the B2 experiment).
_ERROR_LOCK_VIOLATION = 33
# Protocol-bound: ``LockFileEx`` flags (fileapi.h).
_LOCKFILE_FAIL_IMMEDIATELY = 0x1
_LOCKFILE_EXCLUSIVE_LOCK = 0x2


def lock_file(descriptor: int, *, shared: bool = False) -> bool:
    """Try one non-blocking OS lock on byte 0; return False when another holder conflicts."""

    try:
        if sys.platform == "win32":
            if shared:
                return _windows_lock_ex(descriptor, _LOCKFILE_FAIL_IMMEDIATELY)
            import msvcrt

            os.lseek(descriptor, 0, os.SEEK_SET)
            msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            mode = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
            fcntl.flock(descriptor, mode | fcntl.LOCK_NB)
    except (BlockingIOError, PermissionError):
        return False
    except OSError as error:
        # msvcrt reports a held region as EACCES or EDEADLOCK; flock as EWOULDBLOCK.
        if error.errno in HELD_ERRNOS:
            return False
        raise
    return True


def unlock_file(descriptor: int, *, shared: bool = False) -> None:
    """Drop the lock taken by :func:`lock_file` with the same ``shared`` choice."""

    if sys.platform == "win32":
        if shared:
            _windows_unlock_ex(descriptor)
            return
        import msvcrt

        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(descriptor, fcntl.LOCK_UN)


def same_file(descriptor: int, path: Path) -> bool:
    """Whether ``path`` still names the file behind ``descriptor`` (not unlinked or replaced)."""

    try:
        opened, named = os.fstat(descriptor), os.stat(path)
    except OSError:
        return False
    return (opened.st_dev, opened.st_ino) == (named.st_dev, named.st_ino)


def _windows_lock_ex(descriptor: int, flags: int) -> bool:
    """``LockFileEx`` on byte 0 (OVERLAPPED offset 0, the same byte ``msvcrt`` locks)."""

    if sys.platform != "win32":
        raise OSError("LockFileEx exists only on Windows")
    import msvcrt
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    lock = kernel32.LockFileEx
    lock.argtypes = (
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(_Overlapped),
    )
    lock.restype = wintypes.BOOL
    overlapped = _Overlapped()
    if lock(msvcrt.get_osfhandle(descriptor), flags, 0, 1, 0, ctypes.byref(overlapped)):
        return True
    code = ctypes.get_last_error()
    if code == _ERROR_LOCK_VIOLATION:
        return False
    raise ctypes.WinError(code)


def _windows_unlock_ex(descriptor: int) -> None:
    if sys.platform != "win32":
        raise OSError("UnlockFileEx exists only on Windows")
    import msvcrt
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    unlock = kernel32.UnlockFileEx
    unlock.argtypes = (
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(_Overlapped),
    )
    unlock.restype = wintypes.BOOL
    overlapped = _Overlapped()
    if not unlock(msvcrt.get_osfhandle(descriptor), 0, 1, 0, ctypes.byref(overlapped)):
        raise ctypes.WinError(ctypes.get_last_error())


class _Overlapped(ctypes.Structure):
    """Win32 ``OVERLAPPED`` (minwinbase.h); pointer-sized fields keep it right on 32/64 bit."""

    _fields_ = [
        ("Internal", ctypes.c_void_p),
        ("InternalHigh", ctypes.c_void_p),
        ("Offset", ctypes.c_uint32),
        ("OffsetHigh", ctypes.c_uint32),
        ("hEvent", ctypes.c_void_p),
    ]


__all__ = ["HELD_ERRNOS", "lock_file", "same_file", "unlock_file"]

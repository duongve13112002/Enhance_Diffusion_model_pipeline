"""Exclusive per-host instance lock of a local store (decision 371, S4; pre-mortem 3, 12).

A service that keeps its state in a local SQLite store runs as one process per store
(``scaling.max_replicas: 1``). Before its startup recovery touches the store, the process
takes an exclusive OS lock on ``<database>.instance.lock`` next to the database, so a second
process started against the same store is refused instead of failing the first one's live
jobs as "interrupted".

* The lock is the same primitive as the GPU lease (``gpu_lease``): ``flock`` on Linux,
  ``msvcrt.locking`` on Windows; the OS drops it when the holder exits or is killed, so a
  crash never strands a store. The file is never deleted (deleting it would let a second
  process lock a new file while the first still holds the old one).
* The lock belongs to the process: holders in one process (a service restarted in-process,
  tests) share one OS lock through a reference count, and the last release unlocks it.
* The store directory must be on a local filesystem: ``flock`` on network or cluster
  filesystems is emulated, client-local or incoherent, and a Windows share gives no
  host-wide exclusion either. Locality that cannot be verified is refused (fail closed).
"""

from __future__ import annotations

import os
import sys
import threading
import weakref
from dataclasses import dataclass
from pathlib import Path

from . import gpu_lease

# Protocol-bound: the lock file's name is the database file name plus this suffix.
INSTANCE_LOCK_SUFFIX = ".instance.lock"
# Protocol-bound: Win32 ``GetDriveTypeW`` values of local volumes (removable, fixed, RAM
# disk). Every other value (unknown, no root, remote, CD-ROM) is refused.
_LOCAL_DRIVE_TYPES = frozenset({2, 3, 6})
# Protocol-bound: Win32 ``MAX_PATH``, the smallest volume-path buffer ever passed.
_WINDOWS_MAX_PATH = 260


class ServiceInstanceConflictError(RuntimeError):
    """Another process already serves this store; never exposes the store path."""


class StoreLocalityError(ValueError):
    """The store directory is not provably on a local filesystem."""


@dataclass(slots=True)
class _Held:
    descriptor: int
    holders: int


_REGISTRY_LOCK = threading.Lock()
_HELD: dict[str, _Held] = {}


class StoreInstanceHold:
    """One holder's share of the process's store lock; ``release`` is idempotent."""

    def __init__(self, key: str) -> None:
        # Released at garbage collection too, so a dropped holder never pins the lock.
        self._finalizer = weakref.finalize(self, _release, key)

    @property
    def held(self) -> bool:
        return self._finalizer.alive

    def release(self) -> None:
        self._finalizer()


def hold_store_instance(database_path: Path) -> StoreInstanceHold:
    """Take this process's exclusive instance lock of the store at ``database_path``.

    Raises :class:`ServiceInstanceConflictError` when another process holds it and
    :class:`StoreLocalityError` when the store directory is not verifiably local.
    """

    path = Path(database_path)
    directory = path.parent.resolve(strict=True)
    require_local_store_directory(directory)
    lock_path = directory / f"{path.name}{INSTANCE_LOCK_SUFFIX}"
    key = os.path.normcase(os.fspath(lock_path))
    with _REGISTRY_LOCK:
        held = _HELD.get(key)
        if held is None:
            held = _Held(_lock_instance_file(lock_path), 0)
            _HELD[key] = held
        elif not gpu_lease._same_file(held.descriptor, lock_path):
            # The file was replaced under a held lock: another process may lock the new one.
            raise ServiceInstanceConflictError("store instance lock file was replaced")
        held.holders += 1
        return StoreInstanceHold(key)


def _lock_instance_file(lock_path: Path) -> int:
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(lock_path, flags, 0o600)
    try:
        if not gpu_lease._lock_file(descriptor):
            raise ServiceInstanceConflictError("another process already serves this store")
        if not gpu_lease._same_file(descriptor, lock_path):
            gpu_lease._unlock_file(descriptor)
            raise ServiceInstanceConflictError("store instance lock file was replaced")
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


def _release(key: str) -> None:
    with _REGISTRY_LOCK:
        held = _HELD.get(key)
        if held is None:
            return
        held.holders -= 1
        if held.holders > 0:
            return
        del _HELD[key]
        try:
            gpu_lease._unlock_file(held.descriptor)
        finally:
            # Closing the descriptor drops the lock even if the explicit unlock failed.
            os.close(held.descriptor)


def require_local_store_directory(directory: Path) -> None:
    """Refuse a store directory whose filesystem is remote or cannot be verified."""

    if sys.platform == "linux":
        require_local_linux_mount(directory.as_posix())
    elif sys.platform == "win32":
        require_local_windows_volume(os.fspath(directory))
    else:
        raise StoreLocalityError("store directory locality cannot be verified on this platform")


def require_local_linux_mount(target: str) -> None:
    """Refuse a Linux store directory on a known network or cluster filesystem."""

    try:
        kind = gpu_lease.mount_filesystem_type(target, gpu_lease._read_mountinfo())
    except (OSError, ValueError) as error:
        raise StoreLocalityError(
            "store directory filesystem cannot be verified as local"
        ) from error
    if kind in gpu_lease._NETWORK_FILESYSTEMS:
        raise StoreLocalityError(
            f"store directory must be on a local filesystem, not {kind}: its lock there "
            "does not exclude a second process"
        )


def require_local_windows_volume(target: str) -> None:
    """Refuse a UNC path and any volume Windows does not report as local."""

    text = target
    if text.startswith("\\\\?\\"):
        text = text[4:]
        if text[:4].upper() == "UNC\\":
            raise StoreLocalityError("store directory must not be on a network share")
    if text.startswith(("\\\\", "//")):
        raise StoreLocalityError("store directory must not be on a network share")
    try:
        drive_type = windows_drive_type(text)
    except OSError as error:
        raise StoreLocalityError("store directory volume cannot be verified as local") from error
    if drive_type not in _LOCAL_DRIVE_TYPES:
        raise StoreLocalityError("store directory must be on a local volume")


def windows_drive_type(target: str) -> int:
    """``GetDriveTypeW`` of the volume that contains ``target`` (Windows only)."""

    if sys.platform != "win32":
        raise OSError("drive types exist only on Windows")
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    get_volume = kernel32.GetVolumePathNameW
    get_volume.argtypes = (wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD)
    get_volume.restype = wintypes.BOOL
    get_type = kernel32.GetDriveTypeW
    get_type.argtypes = (wintypes.LPCWSTR,)
    get_type.restype = wintypes.UINT
    size = max(len(target) + 1, _WINDOWS_MAX_PATH + 1)
    buffer = ctypes.create_unicode_buffer(size)
    if not get_volume(target, buffer, size):
        raise ctypes.WinError(ctypes.get_last_error())
    return int(get_type(buffer.value))

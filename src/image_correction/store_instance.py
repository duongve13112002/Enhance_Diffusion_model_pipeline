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
  tests) share one OS lock through a reference count, and the last release unlocks it. A
  released hold stays released: an owner that recovers again must take a new hold
  (:func:`ensure_store_instance`), never trust the old object.
* The lock sits next to the database's resolved path, so a symlinked database path locks
  (and is checked) where the data really is. Hard-link aliases cannot be detected.
* The store directory must be on a local filesystem: ``flock`` on network, cluster or FUSE
  filesystems is emulated, client-local or incoherent, and a Windows share gives no
  host-wide exclusion either. Only known local types pass; everything else, and locality
  that cannot be verified, is refused (fail closed).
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
# Safety-bound allowlist (review S4 F3): Linux filesystem types whose ``flock`` is the
# kernel's own lock on a single host's disk or memory. The names are the fstype field of
# ``/proc/self/mountinfo`` (proc_pid_mountinfo(5): ``type[.subtype]``), i.e. the
# ``file_system_type.name`` each driver registers. Every other type is refused by name:
# network and cluster filesystems, every FUSE type (``fuse.*``, ``fuseblk``: rclone, s3fs,
# juicefs, ceph-fuse, gcsfuse grant the lock per client), virtiofs, 9p and unknown types.
_LOCAL_LINUX_FILESYSTEMS = frozenset(
    {"btrfs", "ext2", "ext3", "ext4", "f2fs", "overlay", "tmpfs", "xfs", "zfs"}
)


class ServiceInstanceConflictError(RuntimeError):
    """Another process already serves this store; never exposes the store path."""


class StoreLocalityError(ValueError):
    """The store directory is not provably on a local filesystem."""


@dataclass(slots=True)
class _Held:
    descriptor: int
    holders: int


# Re-entrant: a garbage collection inside a locked section can run a dropped hold's
# finalizer (``_release``) on the same thread, which would deadlock a plain lock.
_REGISTRY_LOCK = threading.RLock()
_HELD: dict[str, _Held] = {}


class StoreInstanceHold:
    """One holder's share of the process's store lock; ``release`` is idempotent."""

    def __init__(self, key: str, lock_path: Path) -> None:
        self._key = key
        self._lock_path = lock_path
        # Released at garbage collection too, so a dropped holder never pins the lock.
        self._finalizer = weakref.finalize(self, _release, key)

    @property
    def held(self) -> bool:
        """Whether this hold still keeps the process's lock (false once released)."""
        with _REGISTRY_LOCK:
            return self._finalizer.alive and self._key in _HELD

    def release(self) -> None:
        self._finalizer()

    def _reusable(self) -> bool:
        """True while held on the lock file still at its path; a replaced file is refused
        exactly as a new share refuses it (review S4 N3)."""
        with _REGISTRY_LOCK:
            if not self.held:
                return False
            if not gpu_lease._same_file(_HELD[self._key].descriptor, self._lock_path):
                raise ServiceInstanceConflictError("store instance lock file was replaced")
            return True


def ensure_store_instance(hold: StoreInstanceHold | None, database_path: Path) -> StoreInstanceHold:
    """Return ``hold`` while it still holds the lock, else take the lock again.

    Every recovery calls this first: an owner keeps its released hold after a close, so a
    hold that is merely present proves nothing (review S4 F1). A kept hold whose lock file
    was replaced is refused (review S4 N3).
    """

    if hold is not None and hold._reusable():
        return hold
    return hold_store_instance(database_path)


def hold_store_instance(database_path: Path) -> StoreInstanceHold:
    """Take this process's exclusive instance lock of the store at ``database_path``.

    Raises :class:`ServiceInstanceConflictError` when another process holds it and
    :class:`StoreLocalityError` when the store directory is not verifiably local.
    """

    # The database path itself is resolved (a final symlink included), so every alias of
    # one store locks one file, and locality is checked where the data lives.
    resolved = Path(database_path).resolve(strict=False)
    directory = resolved.parent.resolve(strict=True)
    require_local_store_directory(directory)
    lock_path = directory / f"{resolved.name}{INSTANCE_LOCK_SUFFIX}"
    key = os.path.normcase(os.fspath(lock_path))
    with _REGISTRY_LOCK:
        held = _HELD.get(key)
        if held is None:
            held = _Held(_lock_instance_file(lock_path), 0)
            _HELD[key] = held
        # Counted before anything below allocates: a collection that runs a dropped
        # holder's finalizer here can never drop the last share under this new one.
        held.holders += 1
        try:
            if not gpu_lease._same_file(held.descriptor, lock_path):
                # Replaced under a held lock: another process may lock the new file.
                raise ServiceInstanceConflictError("store instance lock file was replaced")
            return StoreInstanceHold(key, lock_path)
        except BaseException:
            _release(key)
            raise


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
    """Admit a Linux store directory only on a known local filesystem type (allowlist)."""

    try:
        kind = gpu_lease.mount_filesystem_type(target, gpu_lease._read_mountinfo())
    except (OSError, ValueError) as error:
        raise StoreLocalityError(
            "store directory filesystem cannot be verified as local"
        ) from error
    if kind not in _LOCAL_LINUX_FILESYSTEMS:
        raise StoreLocalityError(
            f"store directory must be on a local filesystem, not {kind}: its lock there "
            "is not known to exclude a second process"
        )


def require_local_windows_volume(target: str) -> None:
    """Refuse a UNC path and any volume Windows does not report as local."""

    # Separators are normalised for the checks and the lookup (a "\\?\UNC/..." form is a
    # share too); a "\\?\" prefix is kept, because a path longer than MAX_PATH needs it.
    text = target.replace("/", "\\")
    if text.startswith("\\\\?\\"):
        if text[4:].split("\\", 1)[0].upper() == "UNC":
            raise StoreLocalityError("store directory must not be on a network share")
    elif text.startswith("\\\\"):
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

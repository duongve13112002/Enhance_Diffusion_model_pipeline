"""Proof that a lock directory sits on a local filesystem (pre-mortem classes 3 and 12).

GPU lease, ledger and store instance locks exclude other processes only when the OS lock
is the kernel's own lock on one host's disk or memory. ``flock(2)``: NFS clients emulate it
"as fcntl(2) byte-range locks on the entire file" (or treat it as local with ``local_lock``)
and SMB did not propagate it before Linux 5.5; FUSE and cluster filesystems grant locks per
client. So only known local types pass (an allowlist); everything else, and locality that
cannot be verified, is refused (fail closed):

* Linux: the fstype field of ``/proc/self/mountinfo`` (proc_pid_mountinfo(5):
  ``type[.subtype]``) of the mount containing the directory must be in
  :data:`LOCAL_LINUX_FILESYSTEMS`.
* Windows: no UNC or ``\\\\?\\UNC`` path, and ``GetDriveTypeW`` of its volume must be a local
  type (removable, fixed, RAM disk).
* Any other platform: refused.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

# Safety-bound allowlist (review S4 F3): Linux filesystem types whose ``flock`` is the
# kernel's own lock on a single host's disk or memory (``file_system_type.name`` each driver
# registers). Every other type is refused by name: network and cluster filesystems, every
# FUSE type (``fuse.*``, ``fuseblk``), virtiofs, 9p and unknown types.
LOCAL_LINUX_FILESYSTEMS = frozenset(
    {"btrfs", "ext2", "ext3", "ext4", "f2fs", "overlay", "tmpfs", "xfs", "zfs"}
)
# Protocol-bound: Win32 ``GetDriveTypeW`` values of local volumes (removable, fixed, RAM
# disk). Every other value (unknown, no root, remote, CD-ROM) is refused.
LOCAL_DRIVE_TYPES = frozenset({2, 3, 6})
# Protocol-bound: Win32 ``MAX_PATH``, the smallest volume-path buffer ever passed.
_WINDOWS_MAX_PATH = 260
_MOUNT_ESCAPE = re.compile(r"\\([0-7]{3})")


class LocalFilesystemError(ValueError):
    """A lock directory is not provably on a local filesystem; never exposes the path."""


def require_local_directory(directory: Path, *, purpose: str) -> None:
    """Refuse ``directory`` unless its filesystem is provably local on this platform.

    ``purpose`` names the directory in the error ("GPU lease directory", "store directory").
    """

    if sys.platform == "linux":
        require_local_linux_mount(directory.as_posix(), purpose=purpose)
    elif sys.platform == "win32":
        require_local_windows_volume(os.fspath(directory), purpose=purpose)
    else:
        raise LocalFilesystemError(f"{purpose} locality cannot be verified on this platform")


def read_mountinfo() -> str:
    with open("/proc/self/mountinfo", encoding="utf-8", errors="surrogateescape") as handle:
        return handle.read()


def mount_filesystem_type(target: str, mountinfo: str) -> str:
    """Return the filesystem type of the mount that contains absolute POSIX ``target``.

    The longest containing mount point wins; for equal mount points the later line
    (the overmount) wins. Any malformed line or a missing match is an error.
    """

    if not target.startswith("/"):
        raise ValueError("mount lookup requires an absolute POSIX path")
    best: str | None = None
    found: str | None = None
    for line in mountinfo.splitlines():
        left, separator, right = line.partition(" - ")
        fields = left.split()
        kinds = right.split()
        if not separator or len(fields) < 5 or not kinds:
            raise ValueError("mountinfo line is malformed")
        point = _MOUNT_ESCAPE.sub(lambda match: chr(int(match.group(1), 8)), fields[4])
        prefix = point.rstrip("/") + "/"
        if (target == point or target.startswith(prefix) or point == "/") and (
            best is None or len(point) >= len(best)
        ):
            best, found = point, kinds[0]
    if found is None:
        raise ValueError("no mount contains the directory")
    return found


def require_local_linux_mount(target: str, *, purpose: str) -> None:
    """Admit a Linux directory only on a known local filesystem type (allowlist)."""

    try:
        kind = mount_filesystem_type(target, read_mountinfo())
    except (OSError, ValueError) as error:
        raise LocalFilesystemError(f"{purpose} filesystem cannot be verified as local") from error
    if kind not in LOCAL_LINUX_FILESYSTEMS:
        raise LocalFilesystemError(
            f"{purpose} must be on a local filesystem, not {kind}: its lock there is not "
            "known to exclude another process"
        )


def require_local_windows_volume(target: str, *, purpose: str) -> None:
    """Refuse a UNC path and any volume Windows does not report as local."""

    # Separators are normalised for the checks and the lookup (a "\\?\UNC/..." form is a
    # share too); a "\\?\" prefix is kept, because a path longer than MAX_PATH needs it.
    text = target.replace("/", "\\")
    if text.startswith("\\\\?\\"):
        if text[4:].split("\\", 1)[0].upper() == "UNC":
            raise LocalFilesystemError(f"{purpose} must not be on a network share")
    elif text.startswith("\\\\"):
        raise LocalFilesystemError(f"{purpose} must not be on a network share")
    try:
        drive_type = windows_drive_type(text)
    except OSError as error:
        raise LocalFilesystemError(f"{purpose} volume cannot be verified as local") from error
    if drive_type not in LOCAL_DRIVE_TYPES:
        raise LocalFilesystemError(f"{purpose} must be on a local volume")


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


__all__ = [
    "LOCAL_DRIVE_TYPES",
    "LOCAL_LINUX_FILESYSTEMS",
    "LocalFilesystemError",
    "mount_filesystem_type",
    "read_mountinfo",
    "require_local_directory",
    "require_local_linux_mount",
    "require_local_windows_volume",
    "windows_drive_type",
]

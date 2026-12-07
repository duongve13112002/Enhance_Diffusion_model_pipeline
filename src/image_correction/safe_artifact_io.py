"""Stable, bounded reads and no-clobber publication for project-owned runtime artifacts."""

from __future__ import annotations

import errno
import hashlib
import os
import stat
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO

_BOUNDED_READ_CHUNK_BYTES = 1_048_576
_REPARSE_POINT_ATTRIBUTE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
# Protocol-bound: link(2) reports a filesystem that cannot create hard links with EPERM
# (Linux man-pages 6.19); FUSE and network filesystems use the generic "not supported"
# codes. Any other failure still fails closed, only with a less specific message.
_NO_HARD_LINK_ERRNOS = frozenset({errno.EPERM, errno.EOPNOTSUPP, errno.ENOTSUP, errno.ENOSYS})


def read_at_most(stream: BinaryIO, size: int) -> bytes:
    """Read up to ``size`` bytes in bounded chunks.

    ``BufferedReader.read(n)`` allocates its result for ``n`` up front: ``MemoryError`` from about
    10**12 and ``OverflowError`` above ``2**63 - 1`` even on a ten-byte file (measured, CPython
    3.12 / Windows 11). A size that comes from a profile limit (``limit + 1``) must never become
    that allocation, so the read loops over chunks of ``_BOUNDED_READ_CHUNK_BYTES``.
    """

    chunks: list[bytes] = []
    remaining = size
    while remaining > 0:
        chunk = stream.read(min(remaining, _BOUNDED_READ_CHUNK_BYTES))
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


class ProjectArtifactSizeError(ValueError):
    """A project artifact exceeded its explicit byte bound."""


class NoClobberPublishUnsupportedError(OSError):
    """This platform or filesystem cannot publish a name without risking a replacement."""


def publish_no_clobber(staging: Path, target: Path) -> bool:
    """Atomically give the complete ``staging`` file the name ``target`` unless it exists.

    Return ``True`` when this call created ``target``. Return ``False`` when ``target``
    already existed: it is left untouched, and the caller must verify it before trusting
    it. The step never replaces an existing name, so two concurrent writers of one
    content-addressed name cannot overwrite each other (R3-STORE-1).

    On Windows ``staging`` is renamed, so it is gone after ``True``. On POSIX it is
    hard-linked, so it remains a second name of the published file until the caller
    removes it. In every case the caller still owns ``staging`` cleanup. A platform or
    filesystem without the primitive raises ``NoClobberPublishUnsupportedError``; there
    is no fallback to a replacing rename.
    """

    publisher = _NO_CLOBBER_PUBLISHERS.get(os.name)
    if publisher is None:
        raise NoClobberPublishUnsupportedError(
            errno.ENOSYS, "no-clobber publication is unavailable on this platform"
        )
    try:
        publisher(staging, target)
    except FileExistsError:
        return False
    return True


def _rename_without_replace(staging: Path, target: Path) -> None:
    # Windows only: os.rename calls MoveFileExW without MOVEFILE_REPLACE_EXISTING, which
    # fails with ERROR_ALREADY_EXISTS (FileExistsError) and works on NTFS and ReFS. On
    # POSIX os.rename replaces silently, so this adapter is never selected there.
    os.rename(staging, target)


def _link_without_replace(staging: Path, target: Path) -> None:
    # POSIX: link(2) fails with EEXIST and never overwrites an existing name.
    # follow_symlinks=False links the staging name itself (linkat without
    # AT_SYMLINK_FOLLOW), as os.replace would have moved it.
    try:
        os.link(staging, target, follow_symlinks=False)
    except NotImplementedError as error:
        # The os.link docstring (3.12): follow_symlinks "may not be implemented on your
        # platform" and then raises NotImplementedError. Fail closed; never follow.
        raise NoClobberPublishUnsupportedError(
            errno.ENOSYS, "this platform cannot hard-link a name without following it"
        ) from error
    except OSError as error:
        # EEXIST (FileExistsError) is not in the set, so it reaches the caller as is.
        if error.errno in _NO_HARD_LINK_ERRNOS:
            raise NoClobberPublishUnsupportedError(
                error.errno, "the artifact filesystem cannot create hard links"
            ) from error
        raise


# Explicit platform adapters keyed by ``os.name`` (safety-bound: the replacing POSIX
# rename must never be selected).
_NO_CLOBBER_PUBLISHERS: dict[str, Callable[[Path, Path], None]] = {
    "nt": _rename_without_replace,
    "posix": _link_without_replace,
}


def require_safe_project_artifact_path(
    path: Path,
    *,
    project_root: Path,
    must_exist: bool,
    require_file: bool = True,
) -> Path:
    """Validate containment and reject link-like components at time of use."""

    candidate, _ = _inspect_safe_project_artifact_path(
        path,
        project_root=project_root,
        must_exist=must_exist,
        require_file=require_file,
    )
    return candidate


def read_bounded_project_file(
    path: Path,
    *,
    max_bytes: int,
    project_root: Path,
    expected_bytes: int | None = None,
    expected_sha256: str | None = None,
    require_single_link: bool = False,
) -> bytes:
    """Read one regular file while binding its path to one stable descriptor."""

    if max_bytes < 0:
        raise ValueError("project artifact byte bound must not be negative")
    safe_path, initial_path_stat = _inspect_safe_project_artifact_path(
        path,
        project_root=project_root,
        must_exist=True,
        require_file=True,
    )
    if initial_path_stat is None:
        raise FileNotFoundError(safe_path)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(safe_path, flags)
    try:
        opened_stat = os.fstat(descriptor)
        if not stat.S_ISREG(opened_stat.st_mode):
            raise ValueError("project artifact is not a regular file")
        if require_single_link and opened_stat.st_nlink != 1:
            raise ValueError("project artifact has multiple hard links")
        if not os.path.samestat(initial_path_stat, opened_stat):
            raise ValueError("project artifact changed before bounded read")
        _, current_path_stat = _inspect_safe_project_artifact_path(
            safe_path,
            project_root=project_root,
            must_exist=True,
            require_file=True,
        )
        if current_path_stat is None or not os.path.samestat(opened_stat, current_path_stat):
            raise ValueError("project artifact changed before bounded read")
        size = opened_stat.st_size
        if size > max_bytes or (expected_bytes is not None and size != expected_bytes):
            raise ProjectArtifactSizeError("project artifact exceeds its configured bound")
        chunks: list[bytes] = []
        remaining = max_bytes + 1
        while remaining > 0:
            chunk = os.read(descriptor, min(remaining, _BOUNDED_READ_CHUNK_BYTES))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        encoded = b"".join(chunks)
        finished_stat = os.fstat(descriptor)
        if not os.path.samestat(opened_stat, finished_stat) or finished_stat.st_size != size:
            raise ValueError("project artifact changed during bounded read")
        _, final_path_stat = _inspect_safe_project_artifact_path(
            safe_path,
            project_root=project_root,
            must_exist=True,
            require_file=True,
        )
        if final_path_stat is None or not os.path.samestat(opened_stat, final_path_stat):
            raise ValueError("project artifact changed during bounded read")
    finally:
        os.close(descriptor)
    if len(encoded) != size or len(encoded) > max_bytes:
        raise ValueError("project artifact changed during bounded read")
    if expected_sha256 is not None and hashlib.sha256(encoded).hexdigest() != expected_sha256:
        raise ValueError("project artifact identity does not match")
    return encoded


def _inspect_safe_project_artifact_path(
    path: Path,
    *,
    project_root: Path,
    must_exist: bool,
    require_file: bool,
) -> tuple[Path, os.stat_result | None]:
    root = project_root.resolve(strict=True)
    candidate = Path(os.path.abspath(path))
    try:
        relative = candidate.relative_to(root)
    except ValueError as error:
        raise ValueError("project artifact escaped the project root") from error
    if not relative.parts:
        if require_file:
            raise ValueError("the project root is not a project artifact")
        return root, root.lstat()

    current = root
    target_stat: os.stat_result | None = None
    for index, part in enumerate(relative.parts):
        current /= part
        is_target = index == len(relative.parts) - 1
        try:
            metadata = current.lstat()
        except FileNotFoundError:
            if must_exist:
                raise
            break
        if _is_link_like(current, metadata):
            raise ValueError("project artifact path contains a link or junction/reparse point")
        if not is_target and not stat.S_ISDIR(metadata.st_mode):
            raise ValueError("project artifact parent is not a directory")
        if is_target:
            target_stat = metadata

    resolved = candidate.resolve(strict=must_exist)
    if not resolved.is_relative_to(root):
        raise ValueError("project artifact escaped the project root")
    if must_exist and require_file:
        if target_stat is None:
            raise FileNotFoundError(candidate)
        if not stat.S_ISREG(target_stat.st_mode):
            raise ValueError("project artifact is not a regular file")
    return candidate, target_stat


def _is_link_like(path: Path, metadata: os.stat_result) -> bool:
    is_junction = getattr(path, "is_junction", lambda: False)
    file_attributes = getattr(metadata, "st_file_attributes", 0)
    return (
        stat.S_ISLNK(metadata.st_mode)
        or bool(file_attributes & _REPARSE_POINT_ATTRIBUTE)
        or is_junction()
    )


__all__ = [
    "NoClobberPublishUnsupportedError",
    "ProjectArtifactSizeError",
    "publish_no_clobber",
    "read_at_most",
    "read_bounded_project_file",
    "require_safe_project_artifact_path",
]

"""Stable, bounded reads for project-owned runtime artifacts."""

from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path

_BOUNDED_READ_CHUNK_BYTES = 1_048_576
_REPARSE_POINT_ATTRIBUTE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


class ProjectArtifactSizeError(ValueError):
    """A project artifact exceeded its explicit byte bound."""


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
    "ProjectArtifactSizeError",
    "read_bounded_project_file",
    "require_safe_project_artifact_path",
]

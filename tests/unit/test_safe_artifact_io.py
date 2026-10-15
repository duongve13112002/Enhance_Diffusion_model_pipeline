"""Direct boundary tests for project-owned bounded artifact reads."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

import pytest

import image_correction.safe_artifact_io as artifact_io
from image_correction.safe_artifact_io import (
    ProjectArtifactSizeError,
    read_bounded_project_file,
    require_safe_project_artifact_path,
)


def test_regular_artifact_round_trip_and_optional_missing_path(
    project_root: Path,
    project_tmp: Path,
) -> None:
    payload = b"project-owned evidence\x00"
    artifact = project_tmp / "evidence.bin"
    artifact.write_bytes(payload)

    assert (
        require_safe_project_artifact_path(
            artifact,
            project_root=project_root,
            must_exist=True,
        )
        == artifact
    )
    assert (
        read_bounded_project_file(
            artifact,
            max_bytes=len(payload),
            expected_bytes=len(payload),
            expected_sha256=hashlib.sha256(payload).hexdigest(),
            project_root=project_root,
        )
        == payload
    )
    missing = project_tmp / "later.bin"
    assert (
        require_safe_project_artifact_path(
            missing,
            project_root=project_root,
            must_exist=False,
        )
        == missing
    )


def test_bounded_read_rejects_size_hash_and_missing_file(
    project_root: Path,
    project_tmp: Path,
) -> None:
    artifact = project_tmp / "evidence.bin"
    artifact.write_bytes(b"abc")

    with pytest.raises(ValueError, match="negative"):
        read_bounded_project_file(artifact, max_bytes=-1, project_root=project_root)
    with pytest.raises(ProjectArtifactSizeError, match="configured bound"):
        read_bounded_project_file(artifact, max_bytes=2, project_root=project_root)
    with pytest.raises(ProjectArtifactSizeError, match="configured bound"):
        read_bounded_project_file(
            artifact,
            max_bytes=3,
            expected_bytes=4,
            project_root=project_root,
        )
    with pytest.raises(ValueError, match="identity"):
        read_bounded_project_file(
            artifact,
            max_bytes=3,
            expected_sha256="0" * 64,
            project_root=project_root,
        )
    with pytest.raises(FileNotFoundError):
        read_bounded_project_file(
            project_tmp / "missing.bin",
            max_bytes=3,
            project_root=project_root,
        )


def test_artifact_path_rejects_root_directory_file_parent_and_escape(
    project_root: Path,
    project_tmp: Path,
) -> None:
    assert (
        require_safe_project_artifact_path(
            project_root,
            project_root=project_root,
            must_exist=True,
            require_file=False,
        )
        == project_root
    )
    with pytest.raises(ValueError, match="project root"):
        require_safe_project_artifact_path(
            project_root,
            project_root=project_root,
            must_exist=True,
        )
    with pytest.raises(ValueError, match="regular file"):
        require_safe_project_artifact_path(
            project_tmp,
            project_root=project_root,
            must_exist=True,
        )
    with pytest.raises(FileNotFoundError):
        require_safe_project_artifact_path(
            project_tmp / "missing.bin",
            project_root=project_root,
            must_exist=True,
        )
    with pytest.raises(ValueError, match="escaped"):
        require_safe_project_artifact_path(
            project_root.parent / "outside.bin",
            project_root=project_root,
            must_exist=False,
        )

    parent_file = project_tmp / "parent.bin"
    parent_file.write_bytes(b"not a directory")
    with pytest.raises(ValueError, match="parent is not a directory"):
        require_safe_project_artifact_path(
            parent_file / "child.bin",
            project_root=project_root,
            must_exist=False,
        )


def test_artifact_symlink_is_rejected_before_read(
    project_root: Path,
    project_tmp: Path,
) -> None:
    target = project_tmp / "target.bin"
    target.write_bytes(b"private")
    link = project_tmp / "linked.bin"
    try:
        link.symlink_to(target)
    except OSError as error:
        pytest.skip(f"file symlink creation unavailable on this host: {error}")

    with pytest.raises(ValueError, match="link or junction"):
        require_safe_project_artifact_path(
            link,
            project_root=project_root,
            must_exist=True,
        )
    with pytest.raises(ValueError, match="link or junction"):
        read_bounded_project_file(link, max_bytes=7, project_root=project_root)


def test_artifact_replacement_before_open_is_detected(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    artifact = project_tmp / "evidence.bin"
    artifact.write_bytes(b"old")
    replacement = project_tmp / "replacement.bin"
    replacement.write_bytes(b"new")
    real_open = os.open

    # POSIX callers (including directory cleanup) pass mode and dir_fd; replace only once.
    def replace_then_open(
        path: os.PathLike[str] | str, flags: int, *args: Any, **kwargs: Any
    ) -> int:
        if replacement.exists():
            replacement.replace(artifact)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(artifact_io.os, "open", replace_then_open)
    with pytest.raises(ValueError, match="changed before bounded read"):
        read_bounded_project_file(artifact, max_bytes=3, project_root=project_root)


def test_artifact_truncation_during_read_is_detected(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    artifact = project_tmp / "evidence.bin"
    artifact.write_bytes(b"original")
    real_read = os.read

    def truncate_then_read(descriptor: int, size: int) -> bytes:
        artifact.write_bytes(b"")
        return real_read(descriptor, size)

    monkeypatch.setattr(artifact_io.os, "read", truncate_then_read)
    with pytest.raises(ValueError, match="changed during bounded read"):
        read_bounded_project_file(artifact, max_bytes=8, project_root=project_root)

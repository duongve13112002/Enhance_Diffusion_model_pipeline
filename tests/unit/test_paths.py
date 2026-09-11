from __future__ import annotations

import os
from pathlib import Path

import pytest

from image_correction.paths import (
    ProjectPathError,
    ProjectPaths,
    _has_foreign_windows_drive,
    resolve_project_path,
)


def test_resolves_an_approved_path_under_project_root(project_tmp: Path) -> None:
    root = project_tmp / "logical-project"
    root.mkdir(exist_ok=True)
    paths = ProjectPaths(root)

    assert paths.resolve("models/sam3") == root / "models" / "sam3"


@pytest.mark.parametrize("candidate", ["../outside", "models/../../outside", "unapproved/value"])
def test_rejects_traversal_and_unapproved_directories(project_tmp: Path, candidate: str) -> None:
    root = project_tmp / "logical-project"
    root.mkdir(exist_ok=True)
    with pytest.raises(ProjectPathError):
        ProjectPaths(root).resolve(candidate)


def test_rejects_symlink_escape_when_supported(project_tmp: Path) -> None:
    root = project_tmp / "logical-project"
    root.mkdir(exist_ok=True)
    outside = project_tmp / "outside"
    outside.mkdir(exist_ok=True)
    link = root / "models"
    if not link.is_symlink():
        try:
            link.symlink_to(outside, target_is_directory=True)
        except (NotImplementedError, OSError):
            pytest.skip("This test host does not permit test symlink creation.")

    with pytest.raises(ProjectPathError):
        resolve_project_path(root, "models/escape", approved_directories={"models"})


def test_rejects_other_windows_drive_when_running_on_windows(project_tmp: Path) -> None:
    if os.name != "nt":
        pytest.skip("Windows drive semantics are platform-specific.")
    root = project_tmp / "logical-project"
    root.mkdir(exist_ok=True)

    with pytest.raises(ProjectPathError):
        resolve_project_path(root, "Z:\\outside", approved_directories={"models"})


def test_windows_drive_syntax_is_foreign_to_a_linux_style_root() -> None:
    assert _has_foreign_windows_drive("C:\\outside\\model.gguf", Path("/project"))

"""Skip decisions for tests that need ignored local model artifacts."""

from __future__ import annotations

from pathlib import Path


def artifact_absent(path: Path) -> bool:
    """Return True only when nothing exists at ``path``.

    A clean CI checkout lacks ignored artifacts, so their tests may skip. A regular file,
    dangling link or other malformed entry at the path is present and must reach validation
    instead of being skipped. The link itself is inspected, never its target.
    """
    try:
        path.lstat()
    except FileNotFoundError:
        return True
    return False

"""Shared runtime scope: application modules and executable operator scripts."""

from __future__ import annotations

from pathlib import Path


def source_files(source: Path) -> list[Path]:
    """Stable module list; never descend into caches or unrelated repository trees."""

    return sorted(
        path
        for directory in (source / "image_correction", source.parent / "scripts")
        for path in directory.rglob("*.py")
        if "__pycache__" not in path.parts
    )


def relative_name(path: Path, source: Path) -> str:
    """Keep existing application keys, and prefix operator keys with ``scripts/``."""

    return path.relative_to(source if path.is_relative_to(source) else source.parent).as_posix()

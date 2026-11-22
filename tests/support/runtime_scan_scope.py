"""Explicit repository audit scope; fixture/tool/config paths never grant exemptions."""

from __future__ import annotations

from pathlib import Path


def _files(directory: Path, suffixes: set[str]) -> list[Path]:
    if not directory.exists():
        return []
    if directory.is_symlink() or directory.is_junction():
        raise ValueError(f"audit scope cannot follow a link: {directory}")
    found = []
    for path in directory.iterdir():
        if path.is_symlink() or path.is_junction():
            raise ValueError(f"audit scope cannot follow a link: {path}")
        if path.name == "__pycache__":
            continue
        if path.is_dir():
            found.extend(_files(path, suffixes))
        elif path.suffix.lower() in suffixes:
            found.append(path)
    return found


def source_files(source: Path) -> list[Path]:
    """Every Python module in the executable/test/config/tool scope, without following links."""
    return sorted(
        path
        for directory in (
            source / "image_correction",
            source.parent / "scripts",
            source.parent / "tests",
            source.parent / "tools",
            source.parent / "configs",
        )
        for path in _files(directory, {".py"})
    )


def data_files(source: Path) -> list[Path]:
    """Configuration and support data are audited as syntax, not trusted labels."""
    return sorted(
        path
        for directory in (
            source / "image_correction",
            source.parent / "configs",
            source.parent / "scripts",
            source.parent / "tests",
            source.parent / "tools",
        )
        for path in _files(directory, {".json", ".yaml", ".yml"})
    )


def other_files(source: Path) -> list[Path]:
    """Non-Python executable/configuration formats require a complete content-bound review."""
    # File-format identifiers are protocol syntax, never semantic word rules.
    suffixes = {
        ".sh",
        ".ps1",
        ".psm1",
        ".psd1",
        ".bat",
        ".cmd",
        ".js",
        ".mjs",
        ".cjs",
        ".pyw",
        ".html",
        ".css",
        ".toml",
        ".ini",
        ".jsonl",
        ".csv",
        ".tsv",
        ".txt",
    }
    return sorted(
        path
        for directory in (
            source / "image_correction",
            source.parent / "configs",
            source.parent / "scripts",
            source.parent / "tests",
            source.parent / "tools",
        )
        for path in _files(directory, suffixes)
    )


def relative_name(path: Path, source: Path) -> str:
    """Keep existing application keys, and prefix operator keys with ``scripts/``."""

    return path.relative_to(source if path.is_relative_to(source) else source.parent).as_posix()

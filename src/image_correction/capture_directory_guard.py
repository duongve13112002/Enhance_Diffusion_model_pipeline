"""One overlap predicate for the opt-in failure-capture directories (decisions 551, 555).

A capture record (a model reply that failed validation) must never be written into, around or
under a directory another component owns: a job's ``vlm/`` audit artifacts, the Claude evidence
tree, a store's artifact root or a call ledger's directory. Otherwise a capture file could be
mistaken for that component's own artifact, or overwrite it. The profile check (lexical, at load)
and the write-site check (resolved paths, so a link planted after load is caught) both use this
module, for the planner capture and the audit capture alike.

Comparison is component-wise (``runs/a`` never overlaps ``runs/ab``), Unicode-NFC folded, case
folded (Windows is case-insensitive) and ignores a trailing dot or space of a component (Windows
drops it), so each alias of one directory compares equal.
"""

from __future__ import annotations

import os
import unicodedata
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Final

from image_correction.paths import _without_extended_drive_prefix

# Protocol-bound: the one project tree captures may live under (ignored by Git). A capture
# directory is a proper subdirectory of it; the root itself holds every run and store.
CAPTURE_TREE_ROOT: Final = "runs"


def directory_parts(value: str) -> tuple[str, ...]:
    """The comparable parts of a project-relative directory or file path.

    ``./``, empty and ``.`` parts are dropped, both separators are accepted and every part is
    NFC-normalised, stripped of trailing dots and spaces and case folded. The fold goes through
    upper case and back (dotless ``i`` and ``I`` both end as ``i``), so a case-insensitive file
    system's own equivalences compare equal; it may fold a few names that stay apart elsewhere, and
    refusing such a rare spelling is the safe side.
    """

    normalized = unicodedata.normalize("NFC", value).replace("\\", "/")
    parts = [part for part in PurePosixPath(normalized).parts if part not in {"", "."}]
    return tuple(
        unicodedata.normalize("NFC", part.rstrip(". ").casefold().upper().casefold())
        for part in parts
    )


def parts_overlap(first: tuple[str, ...], second: tuple[str, ...]) -> bool:
    """Whether one directory equals or contains the other (component-wise)."""

    shorter = min(len(first), len(second))
    return shorter > 0 and first[:shorter] == second[:shorter]


def _overlaps_file(directory: tuple[str, ...], file: tuple[str, ...]) -> bool:
    """Whether ``directory`` is the file's own directory or contains the file.

    A directory nested below the file's directory does not hold the file, so it is apart.
    """

    return (
        bool(file)
        and bool(directory)
        and (directory == file[:-1] or directory == file[: len(directory)])
    )


def _strictly_inside_tree(parts: tuple[str, ...], tree: tuple[str, ...]) -> bool:
    """Whether ``parts`` lies below ``tree`` (the tree itself and anything around it is not)."""

    return len(parts) > len(tree) and parts[: len(tree)] == tree


def _path_parts(path: str | os.PathLike[str]) -> tuple[str, ...]:
    """The comparable parts of a resolved path.

    CPython 3.12 ``ntpath.realpath(strict=False)`` probes a missing path twice and keeps a
    ``\\\\?\\D:\\`` prefix when a concurrent ``mkdir`` changes the Win32 error between the probes
    (3 then 2), so one directory can resolve with and without the prefix. Both spellings name the
    same directory and compare equal here; device and UNC forms are left unchanged.
    """

    return directory_parts(_without_extended_drive_prefix(os.fspath(path)).replace("\\", "/"))


def _resolved_parts(root: Path, value: str) -> tuple[str, ...]:
    """The comparable parts of a project-relative path after links are followed."""

    return _path_parts(os.path.realpath(root / value))


@dataclass(frozen=True, slots=True)
class CaptureNeighbours:
    """The project-relative directories and files a failure capture must stay apart from.

    Each entry is ``(profile key, path)``; the key names the setting in a refusal.
    """

    directories: tuple[tuple[str, str], ...] = ()
    files: tuple[tuple[str, str], ...] = ()

    def lexical_overlap(self, directory: str) -> str | None:
        """The key of the first neighbour a profile directory overlaps, if any."""

        parts = directory_parts(directory)
        if not _strictly_inside_tree(parts, directory_parts(CAPTURE_TREE_ROOT)):
            return CAPTURE_TREE_ROOT
        for key, other in self.directories:
            if parts_overlap(parts, directory_parts(other)):
                return key
        for key, other in self.files:
            if _overlaps_file(parts, directory_parts(other)):
                return key
        return None

    def resolved_overlap(self, root: Path, directory: Path) -> str | None:
        """The key of the first neighbour a resolved capture directory overlaps, if any."""

        parts = _path_parts(directory)
        for key, other in self.directories:
            if parts_overlap(parts, _resolved_parts(root, other)):
                return key
        for key, other in self.files:
            if _overlaps_file(parts, _resolved_parts(root, other)):
                return key
        return None


NO_NEIGHBOURS = CaptureNeighbours()


def write_site_refusal(
    root: Path,
    directory: Path,
    *,
    neighbours: CaptureNeighbours,
    output_directory: str | None,
) -> str | None:
    """Why a capture must not be written into the resolved ``directory``, or ``None``.

    ``output_directory`` is the request's own run directory (the audit artifacts live in its
    ``vlm/``); a capture equal to, inside or around it is refused.
    """

    resolved = _path_parts(directory)
    # The ``runs`` root itself (a link planted to it, or a directory around it) would put the
    # capture next to every run and store; only a proper subdirectory is a capture directory.
    if not _strictly_inside_tree(resolved, _resolved_parts(root, CAPTURE_TREE_ROOT)):
        return CAPTURE_TREE_ROOT
    if output_directory is not None and parts_overlap(
        resolved, _resolved_parts(root, output_directory)
    ):
        return "request.output_dir"
    return neighbours.resolved_overlap(root, directory)


__all__ = [
    "CAPTURE_TREE_ROOT",
    "NO_NEIGHBOURS",
    "CaptureNeighbours",
    "directory_parts",
    "parts_overlap",
    "write_site_refusal",
]

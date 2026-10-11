"""PM disk cleanup: archive small reports, then delete bulky temporary trees.

Usage:
  python purge_tmp.py archive-remove <worktree_dir>...   archive reports, then delete whole worktree dir
  python purge_tmp.py purge-children <dir> <glob>...      delete matching child dirs of <dir>
  python purge_tmp.py purge-older <dir> <hours>            delete children of <dir> older than <hours>

Never reads file contents of any path under a `.secrets` directory; such paths
are neither archived nor listed, only removed together with their parent tree.
"""

from __future__ import annotations

import contextlib
import fnmatch
import os
import shutil
import stat
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
ARCHIVE = PROJECT / ".tmp" / "pm-archive"
REPORT_SUFFIXES = {".md", ".json", ".log", ".txt", ".patch"}
MAX_REPORT_BYTES = 2 * 1024 * 1024


def _inside_project(path: Path, allow_tmp_root: bool = False) -> Path:
    resolved = path.resolve()
    if PROJECT not in resolved.parents or resolved == PROJECT:
        raise SystemExit(f"refusing path outside project tmp: {resolved}")
    if allow_tmp_root and resolved == PROJECT / ".tmp":
        return resolved
    if (PROJECT / ".tmp") not in resolved.parents:
        raise SystemExit(f"refusing path outside .tmp: {resolved}")
    return resolved


def _protected_paths(path: Path) -> set[Path]:
    """Return files listed in any candidate manifest of the enclosing worktree or project.

    Frozen candidate manifests may bind small evidence files under `.tmp/`; deleting
    them breaks the freeze, so purge commands skip any tree that contains one.
    """
    import json

    root = path
    while root != PROJECT and not (root / ".git").exists():
        root = root.parent
    protected: set[Path] = set()
    for pattern in (".tmp/review/candidate-manifest*.json", ".tmp/*/candidate-manifest*.json"):
        for manifest in root.glob(pattern):
            try:
                data = json.loads(manifest.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            entries = data.get("files", []) if isinstance(data, dict) else []
            for entry in entries:
                if isinstance(entry, dict) and isinstance(entry.get("path"), str):
                    protected.add((root / entry["path"]).resolve())
    return protected


def _holds_protected(candidate: Path, protected: set[Path]) -> bool:
    resolved = candidate.resolve()
    return any(item == resolved or resolved in item.parents for item in protected)


def _on_error(func, path, _exc):  # type: ignore[no-untyped-def]
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError as error:
        print(f"  could not remove {path}: {error.__class__.__name__}")


def _size(path: Path) -> int:
    total = 0
    for root, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if d != ".secrets"]
        for name in files:
            with contextlib.suppress(OSError):
                total += os.lstat(os.path.join(root, name)).st_size
    return total


def _archive_reports(worktree: Path) -> int:
    tmp = worktree / ".tmp"
    count = 0
    if not tmp.is_dir():
        return 0
    target_root = ARCHIVE / worktree.name
    for root, dirs, files in os.walk(tmp):
        # Skip credentials, mutant copies and basetemps; reports live at shallow levels.
        dirs[:] = [
            d
            for d in dirs
            if d != ".secrets"
            and "mutant" not in d
            and not d.startswith(("mypy", "pytest", "tests"))
        ]
        for name in files:
            source = Path(root) / name
            if source.suffix.lower() not in REPORT_SUFFIXES:
                continue
            try:
                if source.stat().st_size > MAX_REPORT_BYTES:
                    continue
            except OSError:
                continue
            destination = target_root / source.relative_to(tmp)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            count += 1
    return count


def archive_remove(paths: list[str]) -> None:
    for raw in paths:
        worktree = _inside_project(Path(raw))
        before = _size(worktree)
        archived = _archive_reports(worktree)
        shutil.rmtree(worktree, onerror=_on_error)
        state = "left partially" if worktree.exists() else "removed"
        print(f"{worktree.name}: archived {archived} reports, {state}, ~{before / 2**30:.2f} GB")


def purge_children(directory: str, patterns: list[str]) -> None:
    parent = _inside_project(Path(directory), allow_tmp_root=True)
    protected = _protected_paths(parent)
    freed = 0
    for child in sorted(parent.iterdir()):
        if not child.is_dir() or child.name == ".secrets":
            continue
        if any(fnmatch.fnmatch(child.name, pattern) for pattern in patterns):
            if _holds_protected(child, protected):
                print(f"  kept {child.name} (holds a manifest-bound file)")
                continue
            size = _size(child)
            shutil.rmtree(child, onerror=_on_error)
            freed += size
            print(f"  removed {child.name} ({size / 2**30:.2f} GB)")
    print(f"{parent}: freed ~{freed / 2**30:.2f} GB")


def purge_older(directory: str, hours: float) -> None:
    """Delete every child of <directory> not modified within the last <hours>."""
    import time

    parent = _inside_project(Path(directory))
    cutoff = time.time() - hours * 3600
    protected = _protected_paths(parent)
    removed = kept = 0
    with os.scandir(parent) as entries:
        for entry in entries:
            if entry.name == ".secrets" or _holds_protected(Path(entry.path), protected):
                continue
            try:
                if entry.stat(follow_symlinks=False).st_mtime >= cutoff:
                    kept += 1
                    continue
            except OSError:
                continue
            if entry.is_dir(follow_symlinks=False):
                shutil.rmtree(entry.path, onerror=_on_error)
            else:
                with contextlib.suppress(OSError):
                    os.remove(entry.path)
            removed += 1
    print(f"{parent}: removed {removed} entries, kept {kept} recent entries")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    usage = __doc__ or ""
    if not args:
        raise SystemExit(usage)
    command, *rest = args
    if command == "archive-remove" and rest:
        archive_remove(rest)
    elif command == "purge-children" and len(rest) >= 2:
        purge_children(rest[0], rest[1:])
    elif command == "purge-older" and len(rest) == 2:
        try:
            hours = float(rest[1])
        except ValueError:
            raise SystemExit(f"hours must be a number: {rest[1]!r}") from None
        purge_older(rest[0], hours)
    else:
        raise SystemExit(f"unknown command or missing arguments: {command}\n{usage}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

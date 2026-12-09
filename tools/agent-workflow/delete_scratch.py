"""Junction-safe delete of agent scratch folders (task cliint fix round 4).

Workers delete their scratch only with this helper: an interactive Claude Code console stops at its built-in
"Dangerous rm operation" prompt for `rm -rf` on a working directory or its ancestor, which stalls an unattended
worker. The helper deletes only

- `<project>/.tmp/worktrees/<worktree>/.tmp/<name>[/...]` (scratch inside a worktree), and
- `<project>/.tmp/worktrees/<worktree>` with `--worktree` (a whole worktree, for the PM),

never a folder that holds the current directory, and never through a link: no component of the target may be a
symlink or junction, and links met inside are removed as links (their targets are untouched). Folders it cannot
open are listed, not forced. It prints the bytes freed per target and exits 1 when any target was refused or is not
fully gone; a folder left behind is named with the reason (`LEFT:`), e.g. an empty folder that the calling shell
still holds as its current directory (Windows refuses to remove it: `cd` out and run again).

Usage: python -B <project>/tools/agent-workflow/delete_scratch.py [--worktree] <absolute folder> [...]
"""

from __future__ import annotations

import argparse
import os
import stat
import sys
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
# A copy inside `<project>/.tmp/worktrees/<name>` acts on the canonical project layout.
PROJECT = (
    HERE.parents[2]
    if HERE.parent.name == "worktrees" and HERE.parent.parent.name == ".tmp"
    else HERE
)
MAX_LISTED = 5  # protocol-bound: denied paths printed per target (the count is always printed)


@dataclass
class Outcome:
    target: str
    refused: str | None = None
    freed: int = 0
    gone: bool = False
    denied: list[str] = field(default_factory=list)
    left: str | None = None  # why the folder itself is still there

    def line(self) -> str:
        if self.refused:
            return f"REFUSED {self.target}: {self.refused}"
        mib = self.freed / 1048576
        text = (
            f"{self.target}: freed {self.freed} bytes ({mib:.1f} MiB); gone={self.gone}; "
            f"denied={len(self.denied)}"
        )
        return text + (f"; LEFT: {self.left}" if self.left else "")


def is_link(path: Path) -> bool:
    """A symlink or any reparse point (Windows junction); a missing path is no link."""
    try:
        info = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(info.st_mode):
        return True
    return bool(
        getattr(info, "st_file_attributes", 0)
        & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    )


def _remove_link(path: Path) -> None:
    try:
        os.rmdir(path)  # a junction or directory symlink: removes the link only
    except OSError:
        os.unlink(path)


def _key(path: Path) -> str:
    return os.path.normcase(os.path.abspath(path))


def check_target(target: Path, project: Path, cwd: Path, *, worktree: bool) -> str | None:
    """Why `target` may not be deleted, or None. Lexical only (links are never resolved)."""
    if not target.is_absolute():
        return "give an absolute path"
    norm = Path(os.path.abspath(target))
    worktrees = Path(os.path.abspath(project)) / ".tmp" / "worktrees"
    try:
        rel = Path(os.path.relpath(norm, worktrees))
    except ValueError:
        return "not below <project>/.tmp/worktrees"
    parts = rel.parts
    if not parts or parts[0] in (".", "..") or ".." in parts:
        return "not below <project>/.tmp/worktrees"
    if len(parts) == 1 and not worktree:
        return "a whole worktree needs --worktree"
    if len(parts) == 2 or (len(parts) > 2 and os.path.normcase(parts[1]) != ".tmp"):
        return "only <worktree>/.tmp/<name> (scratch) or a whole worktree may be deleted"
    chain = [project, project / ".tmp", worktrees] + [
        worktrees.joinpath(*parts[: i + 1]) for i in range(len(parts))
    ]
    if any(is_link(p) for p in chain):
        return "a component is a symlink or junction"
    if not norm.is_dir():
        return "not an existing folder"
    for here, there in (
        (_key(cwd), _key(norm)),
        # the real spelling too: a short (8.3) name, other case or linked cwd still names the same folder
        (os.path.normcase(os.path.realpath(cwd)), os.path.normcase(os.path.realpath(norm))),
    ):
        if here == there or here.startswith(there + os.sep):
            return "the current directory is inside it"
    return None


def delete_target(
    target: Path, project: Path = PROJECT, cwd: Path | None = None, *, worktree: bool = False
) -> Outcome:
    out = Outcome(str(target))
    out.refused = check_target(
        target, project, Path.cwd() if cwd is None else cwd, worktree=worktree
    )
    if out.refused:
        return out
    root = Path(os.path.abspath(target))

    def walk(folder: Path) -> None:
        try:
            entries = list(os.scandir(folder))
        except OSError:
            out.denied.append(str(folder))
            return
        for entry in entries:
            path = Path(entry.path)
            try:
                if entry.is_symlink() or is_link(path):
                    _remove_link(path)
                elif entry.is_dir(follow_symlinks=False):
                    walk(path)
                    os.rmdir(path)
                else:
                    size = entry.stat(follow_symlinks=False).st_size
                    os.chmod(path, stat.S_IWRITE)
                    os.unlink(path)
                    out.freed += size
            except OSError:
                out.denied.append(str(path))

    walk(root)
    try:
        os.rmdir(root)
    except OSError as exc:
        # Fix round 5 (verifier): on Windows a folder that is another process's current directory (typically the
        # shell that started this helper from inside it) cannot be removed; this process cannot change that cwd.
        if out.denied:
            out.left = f"{len(out.denied)} entries inside could not be removed"
        else:
            out.left = (
                f"the folder is empty but could not be removed ({exc.strerror or type(exc).__name__}): another "
                "process, usually the calling shell, has it as its current directory or open; leave it "
                "(`cd` out) and run again"
            )
    out.gone = not os.path.lexists(root)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "--worktree",
        action="store_true",
        help="allow deleting a whole <project>/.tmp/worktrees/<name>",
    )
    ap.add_argument("targets", nargs="+", type=Path)
    a = ap.parse_args(argv)
    failed = False
    for target in a.targets:
        outcome = delete_target(target, worktree=a.worktree)
        print(outcome.line())
        for path in sorted(set(outcome.denied))[:MAX_LISTED]:
            print(f"  denied: {path}")
        failed |= bool(outcome.refused) or not outcome.gone
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

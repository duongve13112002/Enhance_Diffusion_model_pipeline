"""Decision 876: inspect an agy worktree from the canonical, ACL-protected checkout."""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import stat
import subprocess
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any, NamedTuple

import worktree_acl as acl

# Git protocol and safety-bound names. A hook directory includes its descendants.
GIT_FILES = {".gitmodules", ".gitattributes", ".gitconfig"}
OBJECT_ID = re.compile(rb"[0-9a-f]{40}(?:[0-9a-f]{24})?")
REGULAR_MODES = {b"100644", b"100755"}
TREE_TYPES = {b"040000": b"tree", b"120000": b"blob", b"160000": b"commit"}
REFUSAL_SUFFIX = ".refused"
ROOT = Path(__file__).resolve().parents[2]


class Entry(NamedTuple):
    mode: bytes
    object_id: bytes


def normalized(name: str) -> str:
    return name.partition(":")[0].rstrip(" .").casefold()


def git_metadata(name: str) -> bool:
    key = normalized(name)
    return key == ".git" or key.startswith(("git~", ".git~"))


def protected(parts: tuple[str, ...], hook_root: tuple[str, ...] | None) -> bool:
    keys = tuple(map(normalized, parts))
    return any(key in GIT_FILES for key in keys) or (
        hook_root is not None and keys[: len(hook_root)] == hook_root
    )


def require_diff_paths(paths: Iterable[str], hook_root: tuple[str, ...] | None = None) -> None:
    """Check both sides of changes using a NUL-delimited, no-renames path inventory."""
    for path in paths:
        parts = tuple(path.replace("\\", "/").split("/"))
        if any(map(git_metadata, parts)) or protected(parts, hook_root):
            raise ValueError(f"Git metadata in integration diff: {path!r}")


def recorded_violation(evidence: Mapping[str, Any] | None) -> bool:
    if evidence is None:
        return False
    verdict = evidence["verdict"]
    return bool(
        verdict.get("hook_violation") or verdict["extra_protected"] or verdict.get("missing_guards")
    ) or any(deny[0] == "protected" for deny in verdict["denies"])


def metadata_dir(root: Path, worktree: Path, policy: dict[str, Any]) -> Path:
    native = acl.native
    native.no_links(root)
    native.no_links(worktree)
    container = root / policy["worktrees_dir"]
    native.no_links(container)
    if (
        not worktree.is_dir()
        or worktree == container
        or not worktree.is_relative_to(container)
        or normalized(worktree.name) != worktree.name.casefold()
    ):
        raise ValueError("invalid worktree identity for integrity check")
    admin = root / ".git" / "worktrees" / worktree.name
    native.no_links(admin)
    if not admin.is_dir():
        raise ValueError("missing canonical worktree metadata")
    reverse = admin / "gitdir"
    native.no_links(reverse)
    regular(reverse, reverse.lstat())
    if Path(reverse.read_text("utf-8").removesuffix("\n")) != worktree / ".git":
        raise ValueError("canonical gitdir does not name the requested worktree")
    return admin


def regular(path: Path, info: os.stat_result) -> None:
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(f"expected a single regular file: {path.name!r}")


def root_git(root: Path, policy: dict[str, Any], runner: Callable[..., Any], *args: str) -> bytes:
    result = acl.native.run(
        root,
        [
            policy["git_command"],
            "--no-replace-objects",
            "--git-dir",
            str(root / ".git"),
            "--work-tree",
            str(root),
            *args,
        ],
        policy["timeout_seconds"],
        runner,
        state_dir=policy["state_dir"],
        policy=policy,
        text=False,
    )
    if result.returncode or not isinstance(result.stdout, bytes):
        raise ValueError("canonical Git metadata command failed")
    return result.stdout


def trusted_config(
    root: Path, path: Path, policy: dict[str, Any], runner: Callable[..., Any], *, optional: bool
) -> dict[bytes, bytes | None]:
    acl.native.no_links(path, missing_ok=optional)
    try:
        regular(path, path.lstat())
    except FileNotFoundError:
        if optional:
            return {}
        raise
    data = root_git(
        root, policy, runner, "config", "--file", str(path), "--no-includes", "--null", "--list"
    )
    if data and not data.endswith(b"\0"):
        raise ValueError("incomplete trusted Git config")
    entries: dict[bytes, bytes | None] = {}
    for record in data.split(b"\0")[:-1]:
        name, separator, value = record.partition(b"\n")
        name = name.lower()
        if not name or name.split(b".", 1)[0] in {b"include", b"includeif"}:
            raise ValueError("malformed config or includes in trusted Git config")
        entries[name] = value if separator else None
    return entries


def trusted_hook_root(
    root: Path, worktree: Path, admin: Path, policy: dict[str, Any], runner: Callable[..., Any]
) -> tuple[str, ...] | None:
    common = root / ".git" / "config"
    settings = trusted_config(root, common, policy, runner, optional=False)
    # ROOT Git commands can read ROOT's own per-worktree config. Reject includes there too.
    trusted_config(root, common.with_name("config.worktree"), policy, runner, optional=True)
    local = trusted_config(root, admin / "config.worktree", policy, runner, optional=True)
    if b"extensions.worktreeconfig" in settings:
        enabled = root_git(
            root,
            policy,
            runner,
            "config",
            "--file",
            str(common),
            "--no-includes",
            "--type=bool",
            "--get",
            "extensions.worktreeConfig",
        )
        if enabled not in (b"true\n", b"false\n"):
            raise ValueError("indeterminate Git worktree config extension")
        if enabled == b"true\n":
            settings.update(local)
    name = b"core.hookspath"
    if name not in settings:
        return None
    raw = settings[name]
    if not raw:
        raise ValueError("indeterminate core.hooksPath")
    value = raw.decode("utf-8")
    path = Path(value)
    parts = path.parts[1:] if path.anchor else path.parts
    if (
        value.startswith(("~", "%("))
        or any(ord(char) < 32 for char in value)
        or (path.drive and not path.is_absolute())
        or acl.native.is_unc(value)
        or any(
            ":" in part or re.search(r"~[0-9]+(?:\.|$)", part) or not normalized(part)
            for part in parts
            if part != ".."
        )
    ):
        raise ValueError("indeterminate core.hooksPath")
    target = Path(os.path.abspath(worktree / path))
    if os.name == "nt" and target.anchor.casefold() == worktree.anchor.casefold():
        target_parts = tuple(map(normalized, target.parts[1:]))
        worktree_parts = tuple(map(normalized, worktree.parts[1:]))
        if target_parts[: len(worktree_parts)] == worktree_parts:
            return target_parts[len(worktree_parts) :]
    elif target.is_relative_to(worktree):
        return tuple(map(normalized, target.relative_to(worktree).parts))
    # An outside lexical path may redirect back into the checkout. Check from the
    # anchor down so an ambiguous alias is refused before it is followed.
    for component in (*reversed(target.parents), target):
        if normalized(component.name) in {".secrets", ".gemini", ".codex", ".claude", ".ssh"}:
            raise ValueError("indeterminate private core.hooksPath")
        try:
            acl.native.no_links(component)
        except FileNotFoundError:
            break
    return None


def read_head(root: Path, admin: Path, policy: dict[str, Any], runner: Callable[..., Any]) -> bytes:
    head = admin / "HEAD"
    acl.native.no_links(head)
    regular(head, head.lstat())
    # An attached HEAD names a ref from ACL-protected Git metadata. Resolve it only in ROOT.
    revision = head.read_bytes().removesuffix(b"\n")
    if revision.startswith(b"ref: refs/"):
        ref = revision.removeprefix(b"ref: ").decode("utf-8")
        if any(c.isspace() or c in "\x00\x7f" for c in ref):
            raise ValueError("invalid canonical worktree HEAD ref")
        revision = root_git(
            root, policy, runner, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}"
        ).removesuffix(b"\n")
    if OBJECT_ID.fullmatch(revision) is None:
        raise ValueError("invalid canonical worktree HEAD object ID")
    return revision


def trusted_head(root: Path, worktree: Path, policy: object) -> str:
    """Read the ACL-protected HEAD even when the worktree must be discarded."""
    cfg = acl.validate(policy)
    admin = metadata_dir(root, worktree, cfg)
    runner = acl.native.controlled_run
    trusted_hook_root(root, worktree, admin, cfg, runner)
    return read_head(root, admin, cfg, runner).decode("ascii")


def tree_entries(
    tree: bytes, oid_size: int, hook_root: tuple[str, ...] | None
) -> dict[tuple[str, ...], Entry]:
    if tree and not tree.endswith(b"\0"):
        raise ValueError("incomplete Git tree inventory")
    entries: dict[tuple[str, ...], Entry] = {}
    for row in tree.split(b"\0")[:-1]:
        fields, sep, path = row.partition(b"\t")
        columns = fields.split(b" ")
        if not sep or len(columns) != 3:
            raise ValueError("malformed Git tree entry")
        mode, kind, oid = columns
        expected = b"blob" if mode in REGULAR_MODES else TREE_TYPES.get(mode)
        if kind != expected or len(oid) != oid_size or OBJECT_ID.fullmatch(oid) is None:
            raise ValueError("invalid Git tree object")
        parts = tuple(os.fsdecode(path).split("/"))
        if any(part in {"", ".", ".."} or "\\" in part for part in parts):
            raise ValueError("invalid Git tree path")
        if protected(parts, hook_root):
            if parts in entries:
                raise ValueError("duplicate Git tree path")
            entries[parts] = Entry(mode, oid)
    return entries


def descendants(root: Path) -> Iterator[tuple[Path, tuple[str, ...], os.stat_result]]:
    pending = [root]
    while pending:
        with os.scandir(pending.pop()) as children:
            for child in children:
                path = Path(child.path)
                parts = path.relative_to(root).parts
                if any(normalized(part) == ".secrets" for part in parts):
                    raise ValueError("protected private entry in the worktree")
                # Windows DirEntry.stat() does not populate st_nlink.
                info = path.lstat()
                if stat.S_ISLNK(info.st_mode) or (
                    getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                ):
                    raise ValueError(f"reparse entry: {parts!r}")
                yield path, parts, info
                if stat.S_ISDIR(info.st_mode):
                    pending.append(path)


def check_inventory(
    worktree: Path,
    expected: dict[tuple[str, ...], Entry],
    limits: dict[str, Any],
    hook_root: tuple[str, ...] | None,
) -> None:
    remaining = limits["max_bytes"]
    for count, (path, parts, info) in enumerate(descendants(worktree), 1):
        if count > limits["link_scan_max_entries"]:
            raise ValueError("incomplete worktree scan: entry limit exceeded")
        if parts == (".git",):
            continue
        if any(map(git_metadata, parts)):
            raise ValueError(f"unexpected Git metadata: {parts!r}")
        tracked = expected.pop(parts, None)
        if tracked is None and protected(parts, hook_root):
            raise ValueError(f"untracked Git-sensitive entry: {parts!r}")
        if stat.S_ISDIR(info.st_mode):
            if tracked is not None and tracked.mode != b"040000":
                raise ValueError(f"Git-sensitive entry changed type: {parts!r}")
            continue
        regular(path, info)
        with path.open("rb") as handle:
            if tracked is None:
                continue
            executable = bool(info.st_mode & stat.S_IXUSR)
            mode = b"100755" if executable else b"100644"
            if tracked.mode not in REGULAR_MODES or (os.name != "nt" and tracked.mode != mode):
                raise ValueError(f"Git-sensitive entry changed mode: {parts!r}")
            remaining -= info.st_size
            if remaining < 0:
                raise ValueError("incomplete worktree scan: blob byte limit exceeded")
            digest = hashlib.new("sha1" if len(tracked.object_id) == 40 else "sha256")
            digest.update(f"blob {info.st_size}\0".encode("ascii"))
            read = 0
            for chunk in iter(lambda: handle.read(65536), b""):
                read += len(chunk)
                if read > info.st_size:
                    raise ValueError(f"Git-sensitive file changed while reading: {parts!r}")
                digest.update(chunk)
            if read != info.st_size or digest.hexdigest().encode("ascii") != tracked.object_id:
                raise ValueError(f"Git-sensitive file changed bytes: {parts!r}")
    if expected:
        raise ValueError(f"missing tracked Git-sensitive entry: {min(expected)!r}")


def marker(root: Path, worktree: Path, policy: object) -> Path:
    return acl.lease_target(root, worktree, policy).with_suffix(REFUSAL_SUFFIX)


def require_usable(root: Path, worktree: Path, policy: object) -> None:
    refusal = marker(root, worktree, policy)
    try:
        refusal.lstat()
    except FileNotFoundError:
        return
    raise ValueError("worktree integrity previously refused; discard this worktree")


def refuse(root: Path, worktree: Path, policy: object, reason: str) -> None:
    """Record a refusal under the existing lease without scanning the worktree."""
    with marker(root, worktree, policy).open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(reason + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def check(
    root: Path,
    worktree: Path,
    runtime: dict[str, Any],
    *,
    hook_violation: bool = False,
    runner: Callable[..., Any] | None = None,
    diff_paths: Iterable[str] = (),
) -> str | None:
    """Under the caller's existing lease, return a durable refusal reason or a clean verdict."""
    policy = acl.validate(runtime["acl"])
    require_usable(root, worktree, policy)
    runner = acl.native.controlled_run if runner is None else runner
    try:
        admin = metadata_dir(root, worktree, policy)
        pointer = worktree / ".git"
        acl.native.no_links(pointer)
        regular(pointer, pointer.lstat())
        expected = f"gitdir: {admin.as_posix()}".encode()
        with pointer.open("rb") as handle:
            if handle.read(len(expected) + 2) not in (expected, expected + b"\n"):
                raise ValueError("worktree .git pointer differs from the canonical pointer")
        hook_root = trusted_hook_root(root, worktree, admin, policy, runner)
        head = read_head(root, admin, policy, runner)
        tree = root_git(
            root, policy, runner, "ls-tree", "-r", "-t", "-z", "--full-tree", head.decode("ascii")
        )
        check_inventory(
            worktree, tree_entries(tree, len(head), hook_root), runtime["turn_check"], hook_root
        )
        if hook_violation:
            raise ValueError("recorded agy hook violation")
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        refuse(root, worktree, policy, reason)
        return reason
    require_diff_paths(diff_paths, hook_root)
    return None


def preflight(
    root: Path, worktree: Path, runtime: dict[str, Any], *, diff_paths: Iterable[str] = ()
) -> str | None:
    cfg = acl.validate(runtime["acl"])
    container = root / cfg["worktrees_dir"]
    acl.native.no_links(container)
    if worktree == container or not worktree.is_relative_to(container):
        raise ValueError("integrity check requires a worktree inside the configured container")
    with acl.lease(root, worktree, runtime["acl"]):
        return check(root, worktree, runtime, diff_paths=diff_paths)


def main() -> int:
    import agy_backend

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("check",))
    parser.add_argument("--worktree", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument(
        "--diff-paths", type=Path, help="NUL-delimited path inventory for integration"
    )
    args = parser.parse_args()
    try:
        runtime = agy_backend.load_config(args.config, root=ROOT)["runtime"]
        worktree = args.worktree.absolute()
        if ".." in worktree.parts or any(normalized(p) == ".secrets" for p in worktree.parts):
            raise ValueError("ambiguous or private worktree path")
        raw = b""
        if args.diff_paths is not None:
            diff = args.diff_paths.absolute()
            if (
                ".." in diff.parts
                or not diff.is_relative_to(ROOT)
                or any(normalized(p) == ".secrets" for p in diff.parts)
            ):
                raise ValueError("diff path inventory must be a project-local artifact")
            acl.native.no_links(diff)
            raw = diff.read_bytes()
            if raw and not raw.endswith(b"\0"):
                raise ValueError("incomplete NUL-delimited diff path inventory")
        reason = preflight(
            ROOT, worktree, runtime, diff_paths=map(os.fsdecode, raw.split(b"\0")[:-1])
        )
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        parser.exit(1, f"worktree integrity refused: {exc}\n")
    if reason is not None:
        parser.exit(1, f"worktree integrity refused: {reason}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

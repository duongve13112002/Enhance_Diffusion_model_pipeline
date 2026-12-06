"""Decision 605: repair inheritance only on an owned, registered Git worktree.

AI and the reset switches are safety-bound, not deployment choices. All executable
locations, the worktree container and the subprocess deadline come from profiles.
Tests inject runners; importing this module performs no process or ACL operation.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import importlib.util
import os
import re
import stat
import subprocess
import sys
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, NamedTuple


def native_module() -> Any:
    """The host loads siblings explicitly, including under isolated Python."""
    source = Path(__file__).resolve().with_name("native_authority.py")
    existing = sys.modules.get("native_authority")
    if existing is not None:
        origin = getattr(existing, "__file__", None)
        if not isinstance(origin, str) or Path(origin).resolve() != source:
            raise ValueError("native authority imported from an untrusted source")
        return existing
    spec = importlib.util.spec_from_file_location("native_authority", source)
    if spec is None or spec.loader is None:
        raise ValueError("missing host native authority resolver")
    module = importlib.util.module_from_spec(spec)
    sys.modules["native_authority"] = module
    spec.loader.exec_module(module)
    return module


native = native_module()

KEYS = {
    "worktrees_dir",
    "lease_dir",
    "git_command",
    "powershell_command",
    "icacls_command",
    "timeout_seconds",
    "state_dir",
    "trusted_extra_principals",
    "worker_principals",
}
RESET_FLAGS = ("/reset", "/T", "/C", "/Q")
READ_SDDL = "& { param($b) $p=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($b)); (Get-Acl -LiteralPath $p).Sddl }"


class TreeUnverifiedError(RuntimeError):
    """Retain the worktree lease until PM establishes complete tree exit."""

    def __init__(self, message: str, *, exit_code: int = 1) -> None:
        super().__init__(message)
        self.exit_code = exit_code


class TurnBinding(NamedTuple):
    """Immutable snapshot bound after acquiring the selected worktree's lease."""

    backend: str
    cwd: str
    session_id: str | None

    def matches(self, entry: object) -> bool:
        return (
            isinstance(entry, dict)
            and entry.get("backend") == self.backend
            and entry.get("cwd") == self.cwd
            and (self.session_id is None or entry.get("session_id") == self.session_id)
        )


def validate(value: object) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != KEYS:
        raise ValueError(f"acl requires exactly {sorted(KEYS)}")
    result = dict(value)
    native.guard_paths().native_principals(value)
    for field in KEYS - {"timeout_seconds", "trusted_extra_principals", "worker_principals"}:
        item = value[field]
        if not isinstance(item, str) or not item or any(c in item for c in "\x00\r\n<>|&;"):
            raise ValueError(f"acl.{field}: nonempty native path required")
        if field.endswith("command"):
            native.absolute(item)
    for field in ("worktrees_dir", "lease_dir"):
        directory = value[field]
        if (
            Path(directory).is_absolute()
            or any(p in {"", ".", ".."} or p.rstrip(" .") != p for p in directory.split("/"))
            or "\\" in directory
            or ":" in directory
        ):
            raise ValueError(f"acl.{field}: unambiguous relative directory required")
    native.state_relative(value["state_dir"])
    if type(value["timeout_seconds"]) is not int or value["timeout_seconds"] <= 0:
        raise ValueError("acl.timeout_seconds: positive integer required")
    return result


def no_links(path: Path) -> None:
    if native.is_unc(str(path)):
        raise ValueError("UNC path refused before metadata")
    for part in (path, *path.parents):
        if part.is_symlink() or part.is_junction():
            raise ValueError(f"linked ACL target refused: {part}")


def lease_target(root: Path, cwd: Path, policy: object, *, create: bool = False) -> Path:
    """The lease file of one worktree; `lease` and the recovery path share this one identity."""
    cfg = validate(policy)
    no_links(root)
    no_links(cwd)
    directory = root / cfg["lease_dir"]
    no_links(directory)
    root, cwd = root.resolve(), cwd.resolve()
    if cwd == root or not cwd.is_relative_to(root) or not directory.resolve().is_relative_to(root):
        raise ValueError("worktree lease paths must stay inside canonical root")
    if create:
        directory.mkdir(parents=True, exist_ok=True)
    identity = hashlib.sha256(os.path.normcase(str(cwd)).encode()).hexdigest()
    target: Path = directory / (identity + ".lock")
    no_links(target)
    return target


# Artifact-bound: the token `lease` writes, `<pid> <uuid4 hex>`; only the pid is ever recorded elsewhere.
LEASE_TOKEN = re.compile(r"([0-9]+) [0-9a-f]{32}")


def retained_lease_owner(target: Path) -> str:
    """Pid text of a retained lease; a missing file is an OSError, anything not a plain lease a ValueError."""
    no_links(target)
    info = target.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("retained worktree lease is not a single regular file")
    match = LEASE_TOKEN.fullmatch(target.read_text("ascii"))
    if match is None:
        raise ValueError("retained worktree lease token is malformed")
    return match[1]


def release_retained_lease(target: Path, owner_pid: int) -> None:
    """Unlink the exact retained lease whose token names `owner_pid`; the token's uuid is not recoverable."""
    if retained_lease_owner(target) != str(owner_pid):
        raise ValueError("retained worktree lease names another launcher; release refused")
    target.unlink()


@contextlib.contextmanager
def lease(root: Path, cwd: Path, policy: object) -> Iterator[Path]:
    """Serialize turns sharing an ACL target, including their preflight and reset.

    No automatic stale-lock deletion: after launcher death the PM must verify the
    recorded owner and repair its worktree before removing the exact stale lease.
    """
    target = lease_target(root, cwd, policy, create=True)
    token = f"{os.getpid()} {uuid.uuid4().hex}"
    try:
        with target.open("x", encoding="ascii") as handle:
            handle.write(token)
    except FileExistsError as exc:
        raise ValueError(
            "worktree turn lease is held; wait or ask PM to inspect a stale owner"
        ) from exc
    retain = False
    try:
        yield target
    except TreeUnverifiedError:
        retain = True
        raise
    finally:
        no_links(target)
        if target.stat().st_nlink != 1 or target.read_text("ascii") != token:
            raise ValueError("worktree lease ownership changed; cleanup refused")
        if not retain:
            target.unlink()


def execute(argv: list[str], cfg: dict[str, Any], runner: Callable[..., Any], *, root: Path) -> Any:
    try:
        result = native.run(
            root, argv, cfg["timeout_seconds"], runner, state_dir=cfg["state_dir"], policy=cfg
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"worktree ACL command failed: {type(exc).__name__}") from exc
    if result.returncode:
        raise ValueError(f"worktree ACL command refused: rc={result.returncode}")
    return result


def registered(root: Path, cwd: Path, cfg: dict[str, Any], runner: Callable[..., Any]) -> Path:
    no_links(root)
    no_links(cwd)
    no_links(root / cfg["worktrees_dir"])
    root, cwd = root.resolve(), cwd.resolve()
    container = (root / cfg["worktrees_dir"]).resolve()
    if cwd in (root, container) or not cwd.is_relative_to(container) or not cwd.is_dir():
        raise ValueError("ACL target must be strictly inside the configured worktrees_dir")
    listing = execute(
        [cfg["git_command"], "-C", str(root), "worktree", "list", "--porcelain", "-z"],
        cfg,
        runner,
        root=root,
    ).stdout
    if not isinstance(listing, str):
        raise ValueError("invalid Git worktree listing")
    paths = [
        Path(row.removeprefix("worktree "))
        for row in listing.split("\x00")
        if row.startswith("worktree ")
    ]
    if not any(p.is_absolute() and p.resolve() == cwd for p in paths):
        raise ValueError("ACL target is not a registered Git worktree of this repository")
    # A listing is insufficient: require both ends of Git's worktree metadata.
    gitfile = cwd / ".git"
    no_links(gitfile)
    if not gitfile.is_file() or gitfile.stat().st_nlink != 1:
        raise ValueError("worktree reciprocal gitdir metadata missing")
    text = gitfile.read_text("utf8").strip()
    if not text.startswith("gitdir: ") or "\n" in text:
        raise ValueError("invalid worktree gitdir pointer")
    pointer = Path(text.removeprefix("gitdir: "))
    metadata = pointer if pointer.is_absolute() else cwd / pointer
    no_links(metadata)
    metadata = metadata.resolve()
    expected = root / ".git/worktrees"
    no_links(expected)
    if metadata.parent != expected or not metadata.is_dir():
        raise ValueError("foreign worktree gitdir refused")
    reverse = metadata / "gitdir"
    no_links(reverse)
    if not reverse.is_file() or reverse.stat().st_nlink != 1:
        raise ValueError("worktree reciprocal gitdir missing")
    backlink = Path(reverse.read_text("utf8").strip())
    if not backlink.is_absolute() or backlink.resolve() != gitfile:
        raise ValueError("worktree reciprocal gitdir mismatch")

    # /T must never traverse a junction, and must never rewrite the DACL of an object a hard link shares with a file
    # outside the tree. The walk covers every folder (an unreadable one is an error, never a silent skip) and
    # runs immediately before every remaining recursive write (pre-turn repair and PM recovery).
    def unreadable(exc: OSError) -> None:
        raise ValueError(f"unreadable descendant prevents recursive ACL reset: {exc}") from exc

    for directory, folders, files in os.walk(cwd, followlinks=False, onerror=unreadable):
        for name in (*folders, *files):
            item = Path(directory) / name
            info = item.lstat()
            if (
                stat.S_ISLNK(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            ):
                raise ValueError(f"reparse descendant prevents recursive ACL reset: {item}")
            if stat.S_ISREG(info.st_mode) and info.st_nlink != 1:
                raise ValueError(f"hard-linked descendant prevents recursive ACL reset: {item}")
    return cwd


def read_sddl(root: Path, cwd: Path, cfg: dict[str, Any], runner: Callable[..., Any]) -> str:
    output = execute(
        [
            cfg["powershell_command"],
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            READ_SDDL,
            base64.b64encode(str(cwd).encode("utf8")).decode("ascii"),
        ],
        cfg,
        runner,
        root=root,
    ).stdout
    if not isinstance(output, str):
        raise ValueError("cannot read the worktree DACL")
    return output.strip()


def flags(root: Path, cwd: Path, cfg: dict[str, Any], runner: Callable[..., Any]) -> str:
    match = re.search(r"D:([A-Z]*)(?=\(|$)", read_sddl(root, cwd, cfg, runner))
    if not match:
        raise ValueError("cannot inspect worktree DACL flags")
    return match[1]


# Protocol-bound: SDDL writes one parenthesised entry per ACE, and the Windows AppContainer package and capability
# SIDs sit in the S-1-15-2 and S-1-15-3 authority ranges (documented well-known SID ranges).
ACE_ENTRY = re.compile(r"\(([^()]*)\)")
# The whole descriptor must match: owner, group, DACL flags, a run of plain ACEs and an optional SACL tail. A
# conditional ACE (nested parentheses), a missing section or trailing text leaves a remainder, which is refused.
SDDL = re.compile(r"O:([^()\s]*?)G:([^()\s]*?)D:([A-Z]*)((?:\([^()]*\))*)(S:.*)?", re.DOTALL)
CAPABILITY_SID = re.compile(r"S-1-15-[23](?:-[0-9]+)*")


class Dacl(NamedTuple):
    """The parts of a worktree folder's security descriptor that can change who may remove the tree."""

    owner: str
    group: str
    flags: str
    aces: tuple[str, ...]
    tail: str


def parse_sddl(sddl: str) -> Dacl:
    match = SDDL.fullmatch(sddl.strip())
    if match is None:
        raise ValueError("cannot read the worktree DACL entries: unparsable security descriptor")
    return Dacl(match[1], match[2], match[3], tuple(ACE_ENTRY.findall(match[4])), match[5] or "")


def root_aces(
    root: Path,
    cwd: Path,
    policy: object,
    *,
    runner: Callable[..., Any] | None = None,
    platform: str | None = None,
) -> Dacl | None:
    """The owner, group, DACL flags, ACEs and SACL tail of the worktree folder itself (a read; nothing is written
    and nothing recurses). `None` off Windows."""
    runner = native.controlled_run if runner is None else runner
    cfg = validate(policy)
    if (sys.platform if platform is None else platform) != "win32":
        return None
    no_links(root)
    no_links(cwd)
    return parse_sddl(read_sddl(root, cwd, cfg, runner))


def dacl_changes(before: Dacl, after: Dacl) -> dict[str, list[str]]:
    """Every difference between two descriptors: ACEs added and removed (multiset), and the other fields by name.
    Anything that differs is residue; nothing is classified as benign."""
    pending = list(before.aces)
    added = []
    for entry in after.aces:
        if entry in pending:
            pending.remove(entry)
        else:
            added.append(entry)
    changed = [
        f"{field}: {old!r} -> {new!r}"
        for field, old, new in (
            ("owner", before.owner, after.owner),
            ("group", before.group, after.group),
            ("flags", before.flags, after.flags),
            ("sacl", before.tail, after.tail),
        )
        if old != new
    ]
    if not added and not pending and before.aces != after.aces:
        changed.append("ace order")
    return {"added": added, "removed": pending, "changed": changed}


def residue(
    root: Path,
    cwd: Path,
    policy: object,
    before: Dacl | None,
    save_dir: str,
    *,
    runner: Callable[..., Any] | None = None,
    platform: str | None = None,
) -> dict[str, Any]:
    """Post-turn ACL step: compare the worktree folder's owner, group, DACL flags, ACEs (added, removed, reordered)
    and SACL tail with the pre-turn descriptor and, on any difference, save its DACL with `icacls /save`
    (non-recursive) to a new owned file under `<worktree>/<save_dir>`. It never writes an ACL: no `/reset`, no `/T`, so
    no recursive write can reach a linked path. `capability` lists the added ACEs with a package or capability SID."""
    runner = native.controlled_run if runner is None else runner
    cfg = validate(policy)
    result: dict[str, Any] = {
        "added": [],
        "removed": [],
        "changed": [],
        "capability": [],
        "saved": None,
    }
    if (sys.platform if platform is None else platform) != "win32":
        return result
    if not isinstance(before, Dacl):
        raise ValueError("no pre-turn DACL was recorded")
    now = root_aces(root, cwd, cfg, runner=runner, platform="win32")
    if now is None:
        raise ValueError("cannot read the worktree DACL")
    result.update(dacl_changes(before, now))
    result["capability"] = [
        e for e in result["added"] if CAPABILITY_SID.fullmatch(e.rsplit(";", 1)[-1])
    ]
    if not (result["added"] or result["removed"] or result["changed"]):
        return result
    if (
        Path(save_dir).is_absolute()
        or any(p in {"", ".", ".."} or p.rstrip(" .") != p for p in save_dir.split("/"))
        or "\\" in save_dir
        or ":" in save_dir
    ):
        raise ValueError("acl save directory must be an unambiguous relative directory")
    directory = cwd / save_dir
    no_links(directory.parent)
    directory.mkdir(parents=True, exist_ok=True)
    no_links(directory)
    if not directory.resolve().is_relative_to(cwd.resolve()):
        raise ValueError("acl save directory must stay inside the worktree")
    saved = directory / (uuid.uuid4().hex + ".acl")
    execute([cfg["icacls_command"], str(cwd), "/save", str(saved)], cfg, runner, root=root)
    try:
        no_links(saved)
        info = saved.lstat()
    except OSError as exc:
        raise ValueError("icacls /save did not leave one nonempty regular file") from exc
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size == 0:
        raise ValueError("icacls /save did not leave one nonempty regular file")
    result["saved"] = str(saved)
    return result


def check(
    root: Path,
    cwd: Path,
    policy: object,
    *,
    after: bool = False,
    runner: Callable[..., Any] | None = None,
    platform: str | None = None,
) -> list[dict[str, str]]:
    runner = native.controlled_run if runner is None else runner
    cfg = validate(policy)
    if (sys.platform if platform is None else platform) != "win32":
        return []
    target = registered(root, cwd, cfg, runner)
    before = flags(root, target, cfg, runner)
    observations = [{"phase": "before", "path": str(target), "flags": before}]
    if after or "AI" not in before:
        # Revalidate immediately before mutation, not merely at turn admission.
        target = registered(root, cwd, cfg, runner)
        execute([cfg["icacls_command"], str(target), *RESET_FLAGS], cfg, runner, root=root)
        result = flags(root, target, cfg, runner)
        observations.append({"phase": "after", "path": str(target), "flags": result})
        if "AI" not in result:
            raise ValueError("worktree DACL still lacks AI after reset; turn refused")
    return observations

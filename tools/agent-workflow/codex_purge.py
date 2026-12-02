"""Owner-side delete of host-unreadable Codex sandbox scratch (task r3-cxpurge; docs/note/R3-codex-worker-parity.md).

CPython 3.12.4+ `os.mkdir(path, 0o700)` on Windows gives the directory a protected DACL (SYSTEM, Administrators,
OWNER RIGHTS). A directory a Codex turn creates that way (pytest basetemp/cache, `tempfile.mkdtemp`) is owned by the
sandbox user and unreadable for the host, so `worktree_acl.registered` refuses every later start. Only the owner can
delete it: the host scans `<cwd>/.tmp/`, lists the top-most entries it cannot read, and runs `PURGE_SOURCE` (a host
constant passed with `-I -S -c`, never a file the worker could rewrite) through the job's own `codex sandbox`
profile. Success is proven only by a host re-scan that finds nothing unreadable; anything else refuses.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

# Profile block `runtime.purge` (configurable; every key required).
KEYS = ("enabled", "timeout_seconds", "scan_max_entries", "max_candidates", "manifest_dir")
# Protocol-bound: the sandbox program's exit codes and the one directory it may work in.
SCAN_DIR = ".tmp"
EXIT_OK, EXIT_REFUSED, EXIT_PARTIAL = 0, 3, 4
# Safety-bound: Win32 device names that alias a device in any directory (with or without an extension); the
# Microsoft "Naming Files" list includes COM0/LPT0 and the superscript digits 1-3. The same set is in PURGE_SOURCE.
RESERVED_DIGITS = "0123456789¹²³"
RESERVED = frozenset(
    ["CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"]
    + [f"{d}{n}" for d in ("COM", "LPT") for n in RESERVED_DIGITS]
)
REPARSE = (
    stat.FILE_ATTRIBUTE_REPARSE_POINT if hasattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT") else 0x400
)


class PurgeRefusedError(ValueError):
    """The purge did not run or did not prove the worktree readable; the reason is the message."""


def validate(value: object) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != set(KEYS):
        raise ValueError(f"runtime.purge requires exactly {sorted(KEYS)}")
    if type(value["enabled"]) is not bool:
        raise ValueError("runtime.purge.enabled: true or false required")
    for key in ("timeout_seconds", "scan_max_entries", "max_candidates"):
        if type(value[key]) is not int or value[key] <= 0:
            raise ValueError(f"runtime.purge.{key}: positive integer required")
    directory = value["manifest_dir"]
    if (
        not isinstance(directory, str)
        or not directory
        or "\\" in directory
        or ":" in directory
        or directory.startswith("/")
        or any(p in {"", ".", ".."} or p.rstrip(" .") != p for p in directory.split("/"))
    ):
        raise ValueError(
            "runtime.purge.manifest_dir: unambiguous project-relative directory required"
        )
    return dict(value)


def name_problem(name: object) -> str | None:
    """Why `name` is not one plain directory-entry name (the same rule runs inside the sandbox program)."""
    if not isinstance(name, str) or not name or len(name) > 255:
        return "empty or overlong name"
    if (
        name in {".", ".."}
        or any(c in name for c in '/\\:*?"<>|')
        or any(ord(c) < 32 for c in name)
    ):
        return "not a single path component"
    if name.rstrip(" .") != name:
        return "trailing dot or space (Win32 strips it)"
    if name.split(".")[0].rstrip(" ").upper() in RESERVED:
        return "reserved device name"
    return None


class Candidate(NamedTuple):
    parts: tuple[str, ...]  # names below <cwd>/.tmp
    dev: int
    ino: int


def _plain(info: os.stat_result) -> bool:
    return not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & REPARSE


def anchors(cwd: Path, lstat: Callable[[Path], os.stat_result] = os.lstat) -> dict[str, list[int]]:
    """Identities of the worktree and its `.tmp`; every component of both must be a plain directory."""
    found: dict[str, list[int]] = {}
    for part in (*reversed(cwd.parents), cwd, cwd / SCAN_DIR):
        info = lstat(part)
        if not _plain(info) or not stat.S_ISDIR(info.st_mode):
            raise PurgeRefusedError(
                f"{part}: link, reparse point or not a directory; nothing purged"
            )
        if part == cwd:
            found["cwd"] = [info.st_dev, info.st_ino]
    found["tmp"] = [info.st_dev, info.st_ino]
    return found


def scan(
    cwd: Path,
    max_entries: int,
    scandir: Callable[[Path], Any] = os.scandir,
    lstat: Callable[[Path], os.stat_result] = os.lstat,
) -> list[Candidate]:
    """Top-most entries below `<cwd>/.tmp` the host cannot list. Links are never followed or listed."""
    tmp = cwd / SCAN_DIR
    try:
        lstat(tmp)
    except FileNotFoundError:
        return []
    anchors(cwd, lstat)
    found: list[Candidate] = []
    stack: list[tuple[str, ...]] = [()]
    seen = 0
    while stack:
        parts = stack.pop()
        path = tmp.joinpath(*parts)
        try:
            with scandir(path) as it:
                names = sorted(e.name for e in it)
        except PermissionError:
            if not parts:
                raise PurgeRefusedError(f"{tmp} itself is unreadable; nothing purged") from None
            info = lstat(path)
            found.append(Candidate(parts, info.st_dev, info.st_ino))
            continue
        except OSError as exc:
            raise PurgeRefusedError(
                f"{path}: scan failed ({type(exc).__name__}); nothing purged"
            ) from exc
        for name in names:
            seen += 1
            if seen > max_entries:
                raise PurgeRefusedError(
                    f"scan of {tmp} passed scan_max_entries={max_entries}; nothing purged"
                )
            info = lstat(path / name)
            if _plain(info) and stat.S_ISDIR(info.st_mode):
                stack.append((*parts, name))
    return sorted(found)


def select(
    found: Iterable[Candidate],
    cwd: Path,
    scratch_root: Path,
    tracked: Iterable[str],
    max_candidates: int,
) -> list[Candidate]:
    """Refuse the whole set when any entry is not deletable under the invariant (module docstring)."""
    chosen = list(found)
    if len(chosen) > max_candidates:
        raise PurgeRefusedError(
            f"{len(chosen)} unreadable entries exceed max_candidates={max_candidates}"
        )
    tmp = cwd / SCAN_DIR
    launcher = launcher_parts(cwd, scratch_root)
    folded_tracked = [tuple(p.casefold() for p in t.split("/")) for t in tracked]
    for item in chosen:
        problems = [n for n in item.parts if name_problem(n)]
        folded = tuple(p.casefold() for p in item.parts)
        if not item.parts or problems:
            raise PurgeRefusedError(f"unsafe entry name {item.parts!r}; nothing purged")
        lowered = tuple(p.casefold() for p in launcher)
        # The launcher's scratch root, its ancestors and its marked worker directories hold ownership markers.
        if lowered and (lowered[: len(folded)] == folded or folded[:-1] == lowered):
            raise PurgeRefusedError(
                f"{tmp.joinpath(*item.parts)} holds launcher scratch markers; nothing purged"
            )
        rel = (SCAN_DIR.casefold(), *folded)
        if any(t[: len(rel)] == rel for t in folded_tracked):
            raise PurgeRefusedError(
                f"{tmp.joinpath(*item.parts)} contains a tracked path; nothing purged"
            )
    return chosen


def launcher_parts(cwd: Path, scratch_root: Path) -> tuple[str, ...]:
    """Names of the launcher scratch root below `<cwd>/.tmp`, compared on resolved, case-normalized paths; `()` only
    when the root is inside the worktree but outside `.tmp` (it can never be a candidate). Anything else refuses, so
    a different spelling of the same directory can never switch the marker exclusion off."""
    try:
        base, tmp = (Path(os.path.normcase(p.resolve())) for p in (cwd, cwd / SCAN_DIR))
        target = Path(os.path.normcase(scratch_root.resolve()))
    except (OSError, RuntimeError) as exc:
        raise PurgeRefusedError(
            f"cannot resolve the launcher scratch root ({type(exc).__name__})"
        ) from exc
    if target.is_relative_to(tmp) and target != tmp:
        return target.relative_to(tmp).parts
    if target.is_relative_to(base) and target not in (base, tmp):
        return ()
    raise PurgeRefusedError(
        f"launcher scratch root {scratch_root} is not strictly inside {cwd}; nothing purged"
    )


def spec(
    cwd: Path, ids: Mapping[str, list[int]], chosen: Sequence[Candidate], max_entries: int
) -> str:
    return json.dumps(
        {
            "cwd": str(cwd),
            "cwd_id": ids["cwd"],
            "tmp_id": ids["tmp"],
            "max_entries": max_entries,
            "entries": [{"parts": list(c.parts), "id": [c.dev, c.ino]} for c in chosen],
        },
        separators=(",", ":"),
    )


# The sandbox program inventories all entries before deleting. Supported inner links are leaves.
# The second pass rechecks each bound parent and leaf before removal. Stdout is one JSON object.
PURGE_SOURCE = r"""
import json, os, stat, sys
R = 0x400
RES = {"CON","PRN","AUX","NUL","CONIN$","CONOUT$"} | {d + n for d in ("COM","LPT") for n in "0123456789¹²³"}
out = {"ok": False, "files": 0, "dirs": 0, "manifest": [], "error": None}
def done(code):
    sys.stdout.write(json.dumps(out)); sys.exit(code)
class Refuse(Exception): pass
def bad(name):
    return (not isinstance(name, str) or not name or len(name) > 255 or name in (".", "..")
            or any(c in name for c in '/\\:*?"<>|') or any(ord(c) < 32 for c in name)
            or name.rstrip(" .") != name or name.split(".")[0].rstrip(" ").upper() in RES)
def identity(st):
    return (st.st_dev, st.st_ino)
def kind(st):
    attrs = getattr(st, "st_file_attributes", 0)
    if attrs & R:
        directory = bool(attrs & stat.FILE_ATTRIBUTE_DIRECTORY)
        if st.st_reparse_tag == stat.IO_REPARSE_TAG_SYMLINK:
            return "dir symlink" if directory else "symlink"
        if st.st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT and directory:
            return "junction"
        return "unsupported reparse point"
    if stat.S_ISLNK(st.st_mode):
        return "symlink"
    if stat.S_ISDIR(st.st_mode):
        return "dir"
    if stat.S_ISREG(st.st_mode):
        return "file"
    return "special file"
def look(path, want=None, expected=None):
    st = os.lstat(path)
    actual = kind(st)
    if expected is not None and actual != expected:
        raise Refuse("link, reparse point or changed node type: " + path)
    if want is not None and identity(st) != tuple(want):
        raise Refuse("identity changed: " + path)
    return st, actual
def bind_dir(path, want=None):
    st, _ = look(path, want, "dir")
    return (path, identity(st))
def check_parents(parents):
    for path, want in parents:
        look(path, want, "dir")
try:
    spec = json.loads(sys.argv[1])
    cwd = spec["cwd"]
    parts = []
    head = cwd
    while True:
        parts.append(head)
        up = os.path.dirname(head)
        if up == head:
            break
        head = up
    anchors = tuple(bind_dir(p) for p in parts[:0:-1])
    anchors += (bind_dir(cwd, spec["cwd_id"]),)
    tmp = os.path.join(cwd, ".tmp")
    anchors += (bind_dir(tmp, spec["tmp_id"]),)
    nodes = []
    for entry in spec["entries"]:
        names = entry["parts"]
        if not names or any(bad(n) for n in names):
            raise Refuse("unsafe name")
        path = tmp
        parents = anchors
        check_parents(parents)
        for n in names[:-1]:
            path = os.path.join(path, n)
            parents += (bind_dir(path),)
        path = os.path.join(path, names[-1])
        stack = [(path, tuple(entry["id"]), "dir", parents)]
        while stack:
            current, want, expected, parents = stack.pop()
            check_parents(parents)
            st, actual = look(current, want, expected)
            if actual == "dir":
                children_parents = parents + ((current, want),)
                with os.scandir(current) as it:
                    for child in it:
                        # Windows directory enumeration exposes tags lstat can hide.
                        if (os.name == "nt" and kind(child.stat(follow_symlinks=False))
                                == "unsupported reparse point"):
                            raise Refuse("unsupported reparse point: " + child.path)
                        cst, child_kind = look(child.path)
                        stack.append((child.path, identity(cst), child_kind, children_parents))
                        if len(nodes) + len(stack) >= spec["max_entries"]:
                            raise Refuse("more than max_entries nodes")
            elif actual == "file" and st.st_nlink == 1:
                out["manifest"].append([os.path.relpath(current, tmp), st.st_size, st.st_mtime_ns])
            elif actual not in ("symlink", "dir symlink", "junction") or st.st_nlink != 1:
                raise Refuse("hard link or special file: " + current)
            nodes.append((current, want, actual, parents))
            if len(nodes) > spec["max_entries"]:
                raise Refuse("more than max_entries nodes")
except Refuse as exc:
    out["error"] = "refused: " + str(exc)
    done(3)
except (OSError, ValueError, KeyError, TypeError) as exc:
    out["error"] = "inventory failed: " + type(exc).__name__ + ": " + str(exc)
    done(3)
failed = []
for current, want, expected, parents in reversed(nodes):
    try:
        check_parents(parents)
        st, actual = look(current, want, expected)
        if actual != "dir" and st.st_nlink != 1:
            raise Refuse("hard link: " + current)
        if actual in ("dir", "dir symlink", "junction"):
            os.rmdir(current)
            out["dirs"] += 1
        else:
            attrs = getattr(st, "st_file_attributes", 0)
            if actual == "file" and attrs & stat.FILE_ATTRIBUTE_READONLY:
                os.chmod(current, stat.S_IWRITE)
            os.unlink(current)
            out["files"] += 1
    except (Refuse, OSError) as exc:
        failed.append(current + ": " + type(exc).__name__)
if failed:
    out["error"] = "partial: " + "; ".join(failed[:20])
    done(4)
out["ok"] = True
done(0)
"""


def lease_problem(cwd: Path, acl: Any, root: Path, policy: object, owner_pid: int) -> str | None:
    """None only when the worktree's lease file names `owner_pid` and no owned process tree is pending."""
    try:
        holder = acl.retained_lease_owner(acl.lease_target(root, cwd, policy))
    except (OSError, ValueError) as exc:
        return f"the worktree lease is not held ({type(exc).__name__})"
    if holder != str(owner_pid):
        return "the worktree lease names another process"
    return None


def write_manifest(directory: Path, root: Path, stem: str, body: Mapping[str, Any]) -> Path:
    resolved = directory.resolve()
    if not resolved.is_relative_to(root.resolve()) or resolved != directory.absolute():
        raise PurgeRefusedError(
            f"purge manifest directory {directory} leaves the project or is linked"
        )
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{stem}.json"
    with target.open("x", encoding="utf-8") as handle:
        json.dump(body, handle, indent=1)
    return target


def run_purge(
    *,
    cwd: Path,
    root: Path,
    scratch_root: Path,
    settings: Mapping[str, Any],
    prefix: Sequence[str],
    interpreter: Callable[[], Path],
    tracked: Callable[[], Iterable[str]],
    runner: Callable[..., Any],
    env: Callable[[], Mapping[str, str]],
    lease_check: Callable[[], str | None],
    stem: str,
    scandir: Callable[[Path], Any] = os.scandir,
    lstat: Callable[[Path], os.stat_result] = os.lstat,
) -> dict[str, Any]:
    """Scan, select, record, delete in the sandbox and prove by re-scan. Raises PurgeRefusedError with the reason."""
    found = scan(cwd, settings["scan_max_entries"], scandir, lstat)
    if not found:
        return {"candidates": 0}
    problem = lease_check()
    if problem:
        raise PurgeRefusedError(f"{len(found)} unreadable entries kept: {problem}")
    chosen = select(found, cwd, scratch_root, tracked(), settings["max_candidates"])
    ids = anchors(cwd, lstat)
    body: dict[str, Any] = {
        "cwd": str(cwd),
        "candidates": [[list(c.parts), c.dev, c.ino] for c in chosen],
    }
    manifest = write_manifest(root / settings["manifest_dir"], root, stem, body)
    argv = [
        *prefix,
        str(interpreter()),
        "-I",
        "-S",
        "-c",
        PURGE_SOURCE,
        spec(cwd, ids, chosen, settings["scan_max_entries"]),
    ]
    try:
        done = runner(
            argv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=settings["timeout_seconds"],
            env=dict(env()),
            cwd=str(root),
            stdin=subprocess.DEVNULL,
        )
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise PurgeRefusedError(
            f"purge sandbox run failed: {type(exc).__name__}; manifest {manifest}"
        ) from exc
    try:
        report = json.loads(str(done.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        report = None
    if not isinstance(report, dict):
        report = {"ok": False, "error": "no JSON object report"}
    body["sandbox"] = {
        "rc": int(done.returncode),
        **{k: report.get(k) for k in ("ok", "files", "dirs", "error")},
    }
    body["sandbox"]["manifest"] = report.get("manifest")
    manifest.with_suffix(".result.json").write_text(json.dumps(body, indent=1), encoding="utf-8")
    left = scan(cwd, settings["scan_max_entries"], scandir, lstat)
    if int(done.returncode) != EXIT_OK or report.get("ok") is not True or left:
        raise PurgeRefusedError(
            f"purge not proven: rc={done.returncode}, error {str(report.get('error'))[:200]!r}, "
            f"{len(left)} unreadable entries remain; manifest {manifest}"
        )
    return {
        "candidates": len(chosen),
        "files": report.get("files"),
        "dirs": report.get("dirs"),
        "manifest": str(manifest),
    }

"""Build the project copy of the Python interpreter that Codex sandbox workers use (decision 596, Windows).

The Codex sandbox runs commands as a separate local user that cannot read the base interpreter of the venv
(`C:\\Users\\<user>\\AppData\\Local\\Programs\\Python\\...`), so `.venv\\Scripts\\python.exe` fails there. This script copies
`python.exe`, the DLLs, `DLLs\\` and `Lib\\` (without `site-packages`) into `.tmp/codex-python/`; the launcher puts that
folder first on PATH. Packages from the project venv are hard-linked into its own Lib/site-packages;
workers must never write through those links. No source bytes or attributes are changed. Rebuild after installs
with --force; --check compares the manifest inventory with the source venv. POSIX needs no interpreter copy.

  <.venv python> -B tools/agent-workflow/setup_codex_python.py [--out <dir under the project>] [--force]
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import NoReturn

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = Path(".tmp") / "codex-python"
MANIFEST = "manifest.json"
# Ownership proof for `--force`: a generic manifest.json could belong to anything, this file only to this tool.
OWNER_MARKER = ".setup-codex-python-owner"
OWNER_TOKEN = "setup_codex_python.py"
# Base packages are replaced by the project's venv packages; dependency bytecode is never copied.
SKIP = ("site-packages", "__pycache__")


def refuse(message: str) -> NoReturn:
    raise SystemExit(message)


def base_of(venv: Path) -> Path:
    """The base interpreter folder of a venv: the `home` entry of its pyvenv.cfg."""
    cfg = venv / "pyvenv.cfg"
    plain_path(cfg)
    try:
        lines = cfg.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        refuse(f"cannot read {cfg}: {exc}")
    for line in lines:
        key, _, value = line.partition("=")
        if key.strip().lower() == "home" and value.strip():
            return Path(value.strip())
    refuse(f"no `home` entry in {cfg}")


def plain_path(path: Path) -> None:
    """Refuse links/reparse points by metadata, including existing parent components."""
    for part in (*reversed(path.absolute().parents), path.absolute()):
        try:
            info = part.lstat()
        except FileNotFoundError:
            break
        except OSError as exc:
            refuse(f"cannot inspect {part}: {exc}")
        if stat.S_ISLNK(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            refuse(f"link or reparse point is not allowed: {part}")


def tree(path: Path, skip: tuple[str, ...] = ()) -> tuple[list[Path], int]:
    """Inventory regular files and real directories only; do not traverse a linked entry."""
    plain_path(path)
    entries: list[Path] = []
    skipped = 0
    for child in sorted(path.iterdir()):
        plain_path(child)
        if child.name in skip:
            skipped += 1
            continue
        info = child.lstat()
        if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
            refuse(f"cannot copy/link non-regular entry: {child}")
        entries.append(child)
        if stat.S_ISDIR(info.st_mode):
            descendants, count = tree(child, skip)
            entries.extend(descendants)
            skipped += count
    return entries, skipped


def inventory(packages: Path) -> tuple[str, list[Path], int]:
    entries, skipped = tree(packages, ("__pycache__",))
    rows = []
    for entry in entries:
        info = entry.lstat()
        name = entry.relative_to(packages).as_posix()
        # Ignore nlink/ctime: creating or unlinking a hard link changes those in the source too.
        rows.append(
            [name, "dir"]
            if stat.S_ISDIR(info.st_mode)
            else [
                name,
                info.st_size,
                info.st_mtime_ns,
                info.st_dev,
                info.st_ino,
                info.st_mode,
                getattr(info, "st_file_attributes", 0),
            ]
        )
    digest = hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()
    return digest, entries, skipped


def owned(out: Path) -> bool:
    """True only for a real directory (not a link) carrying this tool's marker with its token."""
    marker = out / OWNER_MARKER
    plain_path(out)
    plain_path(marker)
    if out.is_symlink() or not out.is_dir() or marker.is_symlink() or not marker.is_file():
        return False
    try:
        return marker.read_text(encoding="utf-8") == OWNER_TOKEN
    except OSError:
        return False


def build(
    base: Path, out: Path, root: Path, force: bool = False, *, venv: Path | None = None
) -> dict[str, object]:
    """Copy the runtime and hard-link project packages. Only the host may run this builder."""
    plain_path(out)
    plain_path(base)
    out = out.resolve()
    if not out.is_relative_to(root.resolve()) or out == root.resolve():
        refuse(f"--out must be a folder inside the project root {root}: {out}")
    if (
        out == base.resolve()
        or out.is_relative_to(base.resolve())
        or base.resolve().is_relative_to(out)
    ):
        refuse("--out must not be inside the base installation (it is read-only here)")
    exe = base / "python.exe"
    lib = base / "Lib"
    plain_path(exe)
    plain_path(lib / "os.py")
    if not exe.is_file() or not (lib / "os.py").is_file():
        refuse(f"{base} is not a Windows CPython folder (python.exe and Lib/os.py expected)")
    venv = venv or root / ".venv"
    plain_path(venv)
    venv = venv.resolve()
    if not venv.is_relative_to(root.resolve()):
        refuse(f"--venv must be inside the project root: {venv}")
    if out.is_relative_to(venv) or venv.is_relative_to(out):
        refuse("--out must not overlap the source venv")
    packages = venv / "Lib" / "site-packages"
    plain_path(packages)
    if not packages.is_dir():
        refuse(f"no project packages at {packages}")
    digest, package_entries, skipped = inventory(packages)
    ancestor = out
    while not ancestor.exists():
        ancestor = ancestor.parent
    if packages.stat().st_dev != ancestor.stat().st_dev:
        refuse(f"hard links require the same volume: {packages} -> {out}; no byte-copy fallback")
    # Preflight the base too: copytree must never preserve a junction into the source.
    tree(lib, SKIP)
    copied = [exe, *sorted(base.glob("*.dll"))]
    for path in copied:
        plain_path(path)
    dlls = base / "DLLs"
    plain_path(dlls)
    if dlls.is_dir():
        tree(dlls, ("__pycache__",))
    if out.exists():
        if not owned(out):
            refuse(
                f"{out} exists and was not created by this tool (no {OWNER_MARKER}); nothing replaced"
            )
        if not force:
            refuse(f"{out} exists; pass --force to rebuild it")
        entries, _ = tree(out)
        completion = out / MANIFEST
        if completion.exists():
            completion.unlink()
        # Unlink only: chmod on a read-only hard link would change the canonical venv file.
        for entry in reversed(entries):
            if entry == completion:
                continue
            if entry.is_dir():
                entry.rmdir()
            else:
                entry.unlink()
        out.rmdir()
    out.mkdir(parents=True)
    (out / OWNER_MARKER).write_text(OWNER_TOKEN, encoding="utf-8")
    for path in copied:
        shutil.copy2(path, out / path.name)
    ignore = shutil.ignore_patterns(*SKIP)
    shutil.copytree(lib, out / "Lib", ignore=ignore, symlinks=True)
    if dlls.is_dir():
        shutil.copytree(dlls, out / "DLLs", ignore=ignore, symlinks=True)
    destination = out / "Lib" / "site-packages"
    destination.mkdir()
    linked = 0
    directories = 0
    for source in package_entries:
        target = destination / source.relative_to(packages)
        plain_path(source)
        if source.is_dir():
            target.mkdir()
            directories += 1
        else:
            try:
                os.link(source, target, follow_symlinks=False)
            except OSError as exc:
                refuse(
                    f"cannot hard-link {source} -> {target}: {exc}; build incomplete, use --force"
                )
            linked += 1
    if inventory(packages)[0] != digest:
        refuse("source venv changed during build; build incomplete, use --force")
    manifest: dict[str, object] = {
        "base": str(base),
        "created": dt.datetime.now().isoformat(timespec="seconds"),
        "files_in_root": [p.name for p in copied],
        "lib_files": sum(1 for p in (out / "Lib").rglob("*") if p.is_file()),
        "source_venv": str(venv),
        "package_inventory_sha256": digest,
        "linked_files": linked,
        "package_directories": directories,
        "skipped_pycache_directories": skipped,
    }
    (out / MANIFEST).write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest


def check(out: Path, venv: Path) -> None:
    """Host-side staleness comparison; no worker scans the canonical venv."""
    if not owned(out):
        refuse(f"not a setup-owned Python copy: {out}")
    plain_path(out / MANIFEST)
    try:
        manifest = json.loads((out / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        refuse(f"missing/invalid manifest; rebuild with --force: {exc}")
    plain_path(venv)
    digest, _, _ = inventory(venv / "Lib" / "site-packages")
    if not isinstance(manifest, dict) or (
        manifest.get("source_venv") != str(venv.resolve())
        or manifest.get("package_inventory_sha256") != digest
    ):
        refuse("Python copy is stale; rebuild with --force after changes to the source venv")


def verify(out: Path, timeout_seconds: int) -> str:
    """Start the copy outside the sandbox: it must run, import the standard library and report itself as its prefix."""
    done = subprocess.run(
        [str(out / "python.exe"), "-I", "-c", "import encodings, os, sys; print(sys.prefix)"],
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
        check=False,
    )
    if done.returncode != 0 or Path(done.stdout.strip()).resolve() != out.resolve():
        refuse(
            f"the copy does not run as its own prefix (rc={done.returncode}): {done.stderr.strip()[:300]}"
        )
    return done.stdout.strip()


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "--check",
        action="store_true",
        help="compare the copy's manifest with the source venv; do not build",
    )
    ap.add_argument(
        "--out",
        type=Path,
        default=ROOT / DEFAULT_OUT,
        help="target folder inside the project (default .tmp/codex-python)",
    )
    ap.add_argument(
        "--venv",
        type=Path,
        default=ROOT / ".venv",
        help="the venv whose base interpreter is copied",
    )
    ap.add_argument(
        "--base",
        type=Path,
        help="base interpreter folder (default: `home` of the venv's pyvenv.cfg)",
    )
    ap.add_argument(
        "--force",
        action="store_true",
        help="rebuild a previous copy (only a folder with its manifest)",
    )
    ap.add_argument(
        "--verify-timeout-seconds",
        type=int,
        help="limit for the self-check run (default: runtime.check_timeout_seconds of codex_profiles.json)",
    )
    args = ap.parse_args()
    if sys.platform != "win32":
        refuse(
            "Windows only: on POSIX set runtime.python_dir to null, the venv interpreter works in the sandbox"
        )
    if args.check:
        check(args.out, args.venv)
        print("Python copy inventory matches the source venv")
        return 0
    timeout = args.verify_timeout_seconds
    if timeout is None:
        import codex_backend

        timeout = codex_backend.load_check_timeout()
    if timeout <= 0:
        refuse("--verify-timeout-seconds must be a positive integer")
    base = args.base or base_of(args.venv)
    manifest = build(base, args.out, ROOT, args.force, venv=args.venv)
    prefix = verify(args.out, timeout)
    print(f"copied {manifest['lib_files']} Lib files from {base} to {prefix}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

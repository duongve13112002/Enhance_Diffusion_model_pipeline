"""Build the project copy of the Python interpreter that Codex sandbox workers use (decision 596, Windows).

The Codex sandbox runs commands as a separate local user that cannot read the base interpreter of the venv
(`C:\\Users\\<user>\\AppData\\Local\\Programs\\Python\\...`), so `.venv\\Scripts\\python.exe` fails there. This script copies
`python.exe`, the DLLs, `DLLs\\` and `Lib\\` (without `site-packages`) into `.tmp/codex-python/`; the launcher puts that
folder first on PATH and sets PYTHONPATH to `.venv\\Lib\\site-packages` (codex_backend.child_env). The base installation is
only read, never changed; no ACL is touched. POSIX needs no copy: set `runtime.python_dir` to null there.

  <.venv python> -B tools/agent-workflow/setup_codex_python.py [--out <dir under the project>] [--force]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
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
# Never copied: the venv's own packages (reached through PYTHONPATH) and bytecode caches.
SKIP = ("site-packages", "__pycache__")


def refuse(message: str) -> NoReturn:
    raise SystemExit(message)


def base_of(venv: Path) -> Path:
    """The base interpreter folder of a venv: the `home` entry of its pyvenv.cfg."""
    cfg = venv / "pyvenv.cfg"
    try:
        lines = cfg.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        refuse(f"cannot read {cfg}: {exc}")
    for line in lines:
        key, _, value = line.partition("=")
        if key.strip().lower() == "home" and value.strip():
            return Path(value.strip())
    refuse(f"no `home` entry in {cfg}")


def owned(out: Path) -> bool:
    """True only for a real directory (not a link) carrying this tool's marker with its token."""
    marker = out / OWNER_MARKER
    if out.is_symlink() or not out.is_dir() or marker.is_symlink() or not marker.is_file():
        return False
    try:
        return marker.read_text(encoding="utf-8") == OWNER_TOKEN
    except OSError:
        return False


def build(base: Path, out: Path, root: Path, force: bool = False) -> dict[str, object]:
    """Copy the interpreter runtime of `base` into `out` (inside `root`); returns the manifest."""
    out = out.resolve()
    if not out.is_relative_to(root.resolve()) or out == root.resolve():
        refuse(f"--out must be a folder inside the project root {root}: {out}")
    if out == base.resolve() or out.is_relative_to(base.resolve()):
        refuse("--out must not be inside the base installation (it is read-only here)")
    exe = base / "python.exe"
    lib = base / "Lib"
    if not exe.is_file() or not (lib / "os.py").is_file():
        refuse(f"{base} is not a Windows CPython folder (python.exe and Lib/os.py expected)")
    if out.exists():
        if not owned(out):
            refuse(
                f"{out} exists and was not created by this tool (no {OWNER_MARKER}); nothing replaced"
            )
        if not force:
            refuse(f"{out} exists; pass --force to rebuild it")
        shutil.rmtree(out)
    out.mkdir(parents=True)
    (out / OWNER_MARKER).write_text(OWNER_TOKEN, encoding="utf-8")
    copied = [exe, *sorted(p for p in base.glob("*.dll") if p.is_file())]
    for path in copied:
        shutil.copy2(path, out / path.name)
    ignore = shutil.ignore_patterns(*SKIP)
    shutil.copytree(lib, out / "Lib", ignore=ignore, symlinks=True)
    dlls = base / "DLLs"
    if dlls.is_dir():
        shutil.copytree(dlls, out / "DLLs", ignore=ignore, symlinks=True)
    manifest: dict[str, object] = {
        "base": str(base),
        "created": dt.datetime.now().isoformat(timespec="seconds"),
        "files_in_root": [p.name for p in copied],
        "lib_files": sum(1 for p in (out / "Lib").rglob("*") if p.is_file()),
    }
    (out / MANIFEST).write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest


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
    timeout = args.verify_timeout_seconds
    if timeout is None:
        import codex_backend

        timeout = codex_backend.load_check_timeout()
    if timeout <= 0:
        refuse("--verify-timeout-seconds must be a positive integer")
    base = args.base or base_of(args.venv)
    manifest = build(base, args.out, ROOT, args.force)
    prefix = verify(args.out, timeout)
    print(f"copied {manifest['lib_files']} Lib files from {base} to {prefix}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

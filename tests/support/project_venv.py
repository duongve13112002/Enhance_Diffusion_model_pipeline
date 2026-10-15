"""Test-owned project root with a minimal ``.venv`` for real child-process tests."""

from __future__ import annotations

import shutil
import sys
import sysconfig
from pathlib import Path

import image_correction


def build_project_venv_root(root: Path, *, fixture_scripts: tuple[str, ...] = ()) -> Path:
    """Give ``root`` a ``.venv`` that launches the running interpreter and imports this checkout.

    Production code only accepts ``<root>/.venv``. A worktree carries none and reuses the
    canonical environment by interpreter path, so tests that spawn the project interpreter
    own a tiny venv inside their scratch root instead of depending on the checkout layout.
    The venv reaches the active ``image_correction`` source and the running interpreter's
    packages through a ``.pth`` file, so a child imports the code under test, not another tree.
    ``fixture_scripts`` are repository-relative files copied to the same relative path in ``root``.
    """

    venv = root / ".venv"
    scripts = venv / ("Scripts" if sys.platform == "win32" else "bin")
    scripts.mkdir(parents=True)
    if sys.platform == "win32":
        # The venv launcher resolves the base interpreter through the adjacent pyvenv.cfg.
        shutil.copy2(Path(sys.prefix) / "Scripts" / "python.exe", scripts / "python.exe")
    else:
        (scripts / "python").symlink_to(Path(sys.executable))
    shutil.copy2(Path(sys.prefix) / "pyvenv.cfg", venv / "pyvenv.cfg")
    version_dir = f"python{sys.version_info.major}.{sys.version_info.minor}"
    site_packages = venv / (
        Path("Lib") / "site-packages"
        if sys.platform == "win32"
        else Path("lib") / version_dir / "site-packages"
    )
    site_packages.mkdir(parents=True)
    source_root = Path(image_correction.__file__).resolve().parent.parent
    (site_packages / "checkout.pth").write_text(
        f"{source_root}\n{sysconfig.get_paths()['purelib']}\n", encoding="utf-8"
    )
    repository = Path(__file__).resolve().parents[2]
    for relative in fixture_scripts:
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(repository / relative, target)
    return root

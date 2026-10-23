"""Git-tracked files under ``configs/`` for the "committed profile" tests (R3-RESIDUAL-P3, item 1).

A glob over ``configs/`` also finds the ignored per-machine copies (``*.local.yaml``) that an
operator keeps next to the committed profiles, so a test about the committed profiles would pass or
fail with the laptop it runs on. This helper lists ``git ls-files`` instead. Git failing is an
error: there is no fall back to a glob, which would silently bring the local copies back.
"""

from __future__ import annotations

import subprocess
from fnmatch import fnmatchcase
from functools import cache
from pathlib import Path


@cache
def _listed(root: Path, subdir: str) -> tuple[str, ...]:
    result = subprocess.run(
        ["git", "ls-files", "-z", "--", subdir],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"git ls-files failed in {root}: {result.stderr.decode(errors='replace')}"
        )
    return tuple(name for name in result.stdout.decode("utf-8").split("\0") if name)


def tracked_configs(
    root: Path, pattern: str = "*.yaml", *, subdir: str = "configs", recursive: bool = True
) -> list[Path]:
    """Sorted tracked files below ``root / subdir`` whose name matches ``pattern``.

    ``recursive=False`` keeps only the files directly in ``subdir`` (``Path.glob`` semantics);
    ``recursive=True`` also descends (``Path.rglob``). A path that git lists but the working tree
    lacks (deleted, not yet committed removal) is skipped.
    """

    found: list[Path] = []
    for name in _listed(root, subdir):
        relative = name.removeprefix(f"{subdir}/")
        if not recursive and "/" in relative:
            continue
        if fnmatchcase(relative.rsplit("/", 1)[-1], pattern) and (root / name).is_file():
            found.append(root / name)
    return sorted(found)

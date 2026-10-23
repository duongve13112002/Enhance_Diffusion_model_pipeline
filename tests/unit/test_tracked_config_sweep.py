"""Ratchet: a test never globs ``configs/`` directly (R3-RESIDUAL-P3, item 1).

A glob over ``configs/`` also finds the ignored per-machine copies (``*.local.yaml``), so a test
about the committed profiles would depend on the machine it runs on. Such tests list
``tests.support.tracked_configs.tracked_configs`` (``git ls-files``) instead. A test that must read
the working tree on purpose (a copy under ``tmp_path``, a fixture it writes itself) is registered
below with the reason; a new direct glob that is not registered fails here.
"""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path

import pytest

from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
GLOB_METHODS = frozenset({"glob", "rglob", "iterdir"})

# Project-relative test file -> why a direct glob of ``configs/`` is correct there.
DIRECT_GLOB_ALLOWED: dict[str, str] = {
    "tests/unit/test_profile_reader_strictness.py": (
        "asserts that a copy of the project built under tmp_path holds no wp9/wp10/wp13 profile"
    ),
    "tests/unit/test_qwen21_artifacts.py": (
        "copies tracked artifact manifests (JSON, never ignored) into a tmp tree to re-serialize"
    ),
    "tests/unit/test_vast_kit.py": (
        "stages tracked configs/vast JSON files into a tmp host tree for the Vast kit"
    ),
}

HELPER = "tests/support/tracked_configs.py"


def _direct_globs(path: Path) -> list[int]:
    lines: list[int] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in GLOB_METHODS
            and "configs" in ast.unparse(node)
        ):
            lines.append(node.lineno)
    return lines


def _test_files() -> list[Path]:
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--", "tests"], cwd=ROOT, capture_output=True, check=True
    ).stdout.decode("utf-8")
    return sorted(
        ROOT / name for name in listed.split("\0") if name.endswith(".py") and name != HELPER
    )


def test_no_test_globs_the_configs_directory_unregistered() -> None:
    offenders = {
        path.relative_to(ROOT).as_posix(): lines
        for path in _test_files()
        if (lines := _direct_globs(path))
        and path.relative_to(ROOT).as_posix() not in DIRECT_GLOB_ALLOWED
        and path.name != Path(__file__).name
    }
    assert offenders == {}, "use tests.support.tracked_configs.tracked_configs"


def test_every_registered_exception_still_globs_configs() -> None:
    # An entry that no longer globs configs/ would hide a future direct glob in that file.
    stale = [name for name in DIRECT_GLOB_ALLOWED if not _direct_globs(ROOT / name)]
    assert stale == []
    assert all(reason.strip() for reason in DIRECT_GLOB_ALLOWED.values())


def test_the_scan_sees_a_direct_glob(tmp_path: Path) -> None:
    sample = tmp_path / "sample.py"
    sample.write_text(
        "from pathlib import Path\nROOT = Path('.')\nlist((ROOT / 'configs').rglob('*.yaml'))\n"
        "list(ROOT.glob('configs/*.yaml'))\nlist(ROOT.glob('other/*.yaml'))\n",
        encoding="utf-8",
    )
    assert _direct_globs(sample) == [3, 4]


@pytest.mark.parametrize(
    ("pattern", "recursive", "expected"),
    [
        ("*.yaml", True, True),
        ("*.yaml", False, False),
        ("*.json", True, False),
    ],
)
def test_helper_matches_the_glob_semantics(
    tmp_path: Path, pattern: str, recursive: bool, expected: bool
) -> None:
    _git(tmp_path, "init", "-q")
    nested = tmp_path / "configs" / "services"
    nested.mkdir(parents=True)
    (nested / "deep.yaml").write_text("a: 1\n", encoding="utf-8")
    (tmp_path / "configs" / "top.yaml").write_text("a: 1\n", encoding="utf-8")
    (tmp_path / "configs" / "own.local.yaml").write_text("a: 1\n", encoding="utf-8")
    _git(tmp_path, "add", "configs/services/deep.yaml", "configs/top.yaml")
    names = {p.name for p in tracked_configs(tmp_path, pattern, recursive=recursive)}
    assert ("deep.yaml" in names) is expected
    assert "own.local.yaml" not in names
    assert ("top.yaml" in names) is (pattern == "*.yaml")


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)

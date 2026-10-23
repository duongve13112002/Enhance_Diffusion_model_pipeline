"""Ratchet: a test never globs or copies ``configs/`` directly (R3-RESIDUAL-P3, item 1).

A glob or copy over ``configs/`` also finds the ignored per-machine copies (``*.local.yaml``), so a
test about the committed profiles would depend on the machine it runs on, and a copy would carry
those files into a temp tree. Such tests use ``tests.support.tracked_configs`` (``git ls-files``)
instead. A test that must read the working tree on purpose is registered below with the reason; a
new direct read that is not registered fails here.

The scan is syntactic. It flags ``glob``/``rglob``/``iterdir`` calls and ``shutil.copytree`` calls
whose source mentions ``configs`` directly or through a name bound to a ``configs`` path in the same
or an enclosing scope (assignment, annotated assignment, or a ``for`` over such a value). A
single-file copy such as ``shutil.copy(root / "configs/dev.yaml", ...)`` names its file and cannot
pick up ignored siblings, so it is not flagged. Not checked: names bound by tuple unpacking,
attributes, containers or return values; paths built without the word ``configs``; reads other than
glob, iterdir and copytree (``open``, ``read_text``, ``os.walk``, ``os.listdir``, ``copyfile``).
A name bound in a scope is tracked for that scope and the scopes nested in it, so a same-named
variable elsewhere in the file is not flagged.
"""

from __future__ import annotations

import ast
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
GLOB_METHODS = frozenset({"glob", "rglob", "iterdir"})
COPY_FUNCTIONS = frozenset({"copytree"})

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
# The helper names contain "configs" but return tracked files, not the directory itself.
TRACKED_HELPERS = frozenset({"tracked_configs", "copy_tracked_tree"})


def _call_name(node: ast.Call) -> str:
    return node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")


def _mentions_configs(text: str) -> bool:
    return "configs" in text and text not in TRACKED_HELPERS


def _is_configs_path(node: ast.AST, bound: set[str]) -> bool:
    if isinstance(node, ast.Call) and _call_name(node) in TRACKED_HELPERS:
        return False
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        if _mentions_configs(node.value):
            return True
    elif isinstance(node, ast.Name):
        if node.id in bound or _mentions_configs(node.id):
            return True
    elif isinstance(node, ast.Attribute) and _mentions_configs(node.attr):
        return True
    return any(_is_configs_path(child, bound) for child in ast.iter_child_nodes(node))


SCOPES = (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _own_nodes(scope: ast.AST) -> Iterator[ast.AST]:
    """Nodes of one scope, stopping at nested scopes (those are yielded, not entered)."""

    stack = list(ast.iter_child_nodes(scope))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, SCOPES):
            stack.extend(ast.iter_child_nodes(node))


def _configs_bound_names(scope: ast.AST, inherited: frozenset[str]) -> frozenset[str]:
    bound = set(inherited)
    grew = True
    while grew:
        grew = False
        for node in _own_nodes(scope):
            if isinstance(node, ast.Assign):
                targets, value = node.targets, node.value
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                targets, value = [node.target], node.value
            elif isinstance(node, ast.For):
                targets, value = [node.target], node.iter
            else:
                continue
            if not _is_configs_path(value, bound):
                continue
            for target in targets:
                if isinstance(target, ast.Name) and target.id not in bound:
                    bound.add(target.id)
                    grew = True
    return frozenset(bound)


def _copy_source(node: ast.Call) -> ast.AST | None:
    if node.args:
        return node.args[0]
    return next((keyword.value for keyword in node.keywords if keyword.arg == "src"), None)


def _scan_scope(scope: ast.AST, inherited: frozenset[str], lines: list[int]) -> None:
    bound = _configs_bound_names(scope, inherited)
    for node in _own_nodes(scope):
        if isinstance(node, SCOPES):
            _scan_scope(node, bound, lines)
        elif isinstance(node, ast.Call):
            name = _call_name(node)
            if isinstance(node.func, ast.Attribute) and name in GLOB_METHODS:
                if _is_configs_path(node, bound):
                    lines.append(node.lineno)
            elif name in COPY_FUNCTIONS:
                source = _copy_source(node)
                if source is not None and _is_configs_path(source, bound):
                    lines.append(node.lineno)


def _direct_reads(path: Path) -> list[int]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    lines: list[int] = []
    _scan_scope(tree, frozenset(), lines)
    return sorted(lines)


def _test_files() -> list[Path]:
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--", "tests"], cwd=ROOT, capture_output=True, check=True
    ).stdout.decode("utf-8")
    return sorted(
        ROOT / name for name in listed.split("\0") if name.endswith(".py") and name != HELPER
    )


def test_no_test_reads_the_configs_directory_unregistered() -> None:
    offenders = {
        path.relative_to(ROOT).as_posix(): lines
        for path in _test_files()
        if (lines := _direct_reads(path))
        and path.relative_to(ROOT).as_posix() not in DIRECT_GLOB_ALLOWED
        and path.name != Path(__file__).name
    }
    assert offenders == {}, (
        "use tests.support.tracked_configs (tracked_configs or copy_tracked_tree)"
    )


def test_every_registered_exception_still_reads_configs() -> None:
    # An entry that no longer reads configs/ would hide a future direct read in that file.
    stale = [name for name in DIRECT_GLOB_ALLOWED if not _direct_reads(ROOT / name)]
    assert stale == []
    assert all(reason.strip() for reason in DIRECT_GLOB_ALLOWED.values())


def test_the_scan_sees_a_direct_glob(tmp_path: Path) -> None:
    sample = tmp_path / "sample.py"
    sample.write_text(
        "from pathlib import Path\nROOT = Path('.')\nlist((ROOT / 'configs').rglob('*.yaml'))\n"
        "list(ROOT.glob('configs/*.yaml'))\nlist(ROOT.glob('other/*.yaml'))\n",
        encoding="utf-8",
    )
    assert _direct_reads(sample) == [3, 4]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        # A glob on a name bound to a configs path (assignment, then a loop over a tuple).
        ("bound = ROOT / 'configs'\nlist(bound.glob('*.yaml'))\n", [2]),
        (
            "folder = ROOT / 'configs'\nfor sub in (folder, folder / 'services'):\n"
            "    list(sub.rglob('*.yaml'))\n",
            [3],
        ),
        ("other = ROOT / 'other'\nlist(other.glob('*.yaml'))\n", []),
        ("files = tracked_configs(ROOT)\nlist(files[0].parent.glob('*'))\n", []),
        # A copy of configs/, literal, through a bound name, and by keyword.
        ("import shutil\nshutil.copytree(ROOT / 'configs', tmp / 'configs')\n", [2]),
        ("import shutil\nsource = ROOT / 'configs'\nshutil.copytree(source, tmp)\n", [3]),
        ("import shutil\nshutil.copytree(src=ROOT / 'configs', dst=tmp)\n", [2]),
        ("import shutil\nshutil.copytree(ROOT / 'prompts', tmp)\n", []),
        # A single named file cannot pick up ignored siblings, so it is not a directory read.
        ("import shutil\nshutil.copy(ROOT / 'configs' / 'dev.yaml', tmp)\n", []),
        # A module-level name is visible in a function; a same-named local elsewhere is not.
        (
            "ROOT_CONFIGS = ROOT / 'configs'\ndef build():\n    folder = ROOT_CONFIGS\n"
            "    return list(folder.glob('*.yaml'))\n",
            [4],
        ),
        (
            "def first():\n    root = ROOT / 'configs'\n    return root\n"
            "def second():\n    root = ROOT / 'other'\n    return list(root.glob('*.yaml'))\n",
            [],
        ),
    ],
)
def test_the_scan_sees_each_direct_read_form(
    tmp_path: Path, source: str, expected: list[int]
) -> None:
    sample = tmp_path / "sample.py"
    sample.write_text(source, encoding="utf-8")
    assert _direct_reads(sample) == expected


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

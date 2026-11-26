"""The source-scope closure walk returns exactly what the original full ``ast.walk`` did."""

from __future__ import annotations

import ast
import itertools
import uuid
from collections.abc import Sequence
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import image_correction
from image_correction import image_generation as generation
from image_correction.image_generation import GenerationError


def _reference_closure(here: Path, roots: Sequence[str]) -> tuple[Path, ...]:
    """The pre-optimisation implementation, kept verbatim as the oracle (test-only)."""
    modules = {path.stem for path in here.glob("*.py")}
    pending = list(roots)
    visited: set[str] = set()
    while pending:
        name = pending.pop()
        if name in visited:
            continue
        path = here / (name + ".py")
        if not path.is_file():
            raise GenerationError("generation_scope_missing", 503)
        visited.add(name)
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            targets: set[str] = set()
            if isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if (node.level == 1 and not module) or module == "image_correction":
                    targets.update(alias.name for alias in node.names)
                elif node.level == 1:
                    targets.add(module.split(".")[0])
                elif module.startswith("image_correction."):
                    targets.add(module.split(".")[1])
            elif isinstance(node, ast.Import):
                targets.update(
                    alias.name.split(".")[1]
                    for alias in node.names
                    if alias.name.startswith("image_correction.")
                )
            elif isinstance(node, ast.Call):
                function = node.func
                method = (
                    function.attr
                    if isinstance(function, ast.Attribute)
                    else getattr(function, "id", "")
                )
                if (
                    method in {"import_module", "__import__"}
                    and node.args
                    and isinstance(node.args[0], ast.Constant)
                ):
                    value = node.args[0].value
                    if isinstance(value, str) and value.startswith("image_correction."):
                        targets.add(value.split(".")[1])
                    elif isinstance(value, str) and value.startswith("."):
                        targets.add(value.lstrip(".").split(".")[0])
            items = (
                node.elts
                if isinstance(node, (ast.List, ast.Tuple, ast.Set))
                else node.args
                if isinstance(node, ast.Call)
                else []
            )
            values = [item.value if isinstance(item, ast.Constant) else None for item in items]
            for flag, entry in itertools.pairwise(values):
                if flag == "-m" and isinstance(entry, str):
                    if entry == "image_correction":
                        targets.add("__main__")
                    elif entry.startswith("image_correction."):
                        targets.add(entry.split(".")[1])
            pending.extend(targets & modules - visited)
    return tuple(here / (name + ".py") for name in sorted(visited))


def test_the_real_package_closure_is_the_reference_closure() -> None:
    here = Path(image_correction.__file__).parent

    optimised = generation._walk_implementation_files()

    assert optimised == _reference_closure(here, generation._SCOPE_ROOT_MODULES)
    assert len(optimised) > 100


_NAMES = ("a", "b", "c", "d", "e", "__main__", "__init__")
_name = st.sampled_from(_NAMES)
_STATEMENTS = (
    "from . import {n}",
    "from . import {n}, {m}",
    "from .{n} import thing",
    "from .{n}.sub import thing",
    "from .. import {n}",
    "from ..{n} import thing",
    "from image_correction import {n}",
    "from image_correction.{n} import thing",
    "from image_correction.{n}.sub import thing",
    "from image_correction import *",
    "from other import {n}",
    "import image_correction.{n}",
    "import image_correction.{n}.sub, os",
    "import image_correction",
    "import other.{n}",
    "importlib.import_module('image_correction.{n}')",
    "import_module('.{n}.x')",
    "import_module('..{n}')",
    "import_module('{n}')",
    "import_module(name)",
    "import_module(b'image_correction.{n}')",
    "m.__import__('image_correction.{n}')",
    "__import__('image_correction')",
    "x = ['-m', 'image_correction.{n}']",
    "x = ('-m', 'image_correction.{n}', 'rest')",
    "x = {{'-m', 'image_correction.{n}'}}",
    "x = ['-m', 'image_correction']",
    "x = [y, '-m', 'image_correction.{n}']",
    "x = ['-m', y, 'image_correction.{n}']",
    "x = ['-m', 5, 'image_correction.{n}']",
    "x = ['-m', 'other.{n}']",
    "x = [b'-m', 'image_correction.{n}']",
    "x = ['-m']",
    "x = [['-m', 'image_correction.{n}']]",
    "run('-m', 'image_correction.{n}')",
    "run(a, '-m', 'image_correction')",
    "run('-m', *args)",
    "run(*['-m', 'image_correction.{n}'])",
    "run(x=['-m', 'image_correction.{n}'])",
    "d = {{'k': ['-m', 'image_correction.{n}']}}",
    "def f():\n    return ['-m', 'image_correction.{n}']",
    "def g():\n    from .{n} import thing",
    "class K:\n    x = lambda: import_module('image_correction.{n}')",
    "x = (lambda: ('-m', 'image_correction.{n}'))()",
)
_statement = st.builds(
    lambda template, n, m: template.format(n=n, m=m),
    st.sampled_from(_STATEMENTS),
    _name,
    _name,
)
_module_set = st.dictionaries(_name, st.lists(_statement, max_size=6), max_size=6)


def _write_package(parent: Path, sources: dict[str, list[str]]) -> Path:
    here = parent / uuid.uuid4().hex
    here.mkdir()
    for name, lines in sources.items():
        (here / f"{name}.py").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return here


def _outcome(function: object, here: Path, roots: Sequence[str]) -> object:
    assert callable(function)
    try:
        return function(here, roots)
    except GenerationError as error:
        return ("error", error.args)


@settings(
    max_examples=300,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(sources=_module_set, roots=st.lists(_name, min_size=1, max_size=3))
def test_the_closure_equals_the_reference_for_any_synthetic_module_set(
    tmp_path: Path, sources: dict[str, list[str]], roots: list[str]
) -> None:
    here = _write_package(tmp_path, sources)

    assert _outcome(generation._closure_files, here, roots) == _outcome(
        _reference_closure, here, roots
    )


@pytest.mark.parametrize(
    ("statement", "reached"),
    [
        ("from . import b", True),
        ("from .b import thing", True),
        ("from image_correction import b", True),
        ("from image_correction.b import thing", True),
        ("import image_correction.b", True),
        ("import_module('image_correction.b')", True),
        ("import_module('.b')", True),
        ("__import__('image_correction.b')", True),
        ("x = ['-m', 'image_correction.b']", True),
        ("x = ('-m', 'image_correction.b')", True),
        ("x = {'-m', 'image_correction.b'}", True),
        ("run('-m', 'image_correction.b')", True),
        ("def f():\n    return [['-m', 'image_correction.b']]", True),
        ("from other import b", False),
        ("x = ['-m', 'other.b']", False),
        ("x = ['-m', y, 'image_correction.b']", False),
        ("import_module(name)", False),
    ],
)
def test_each_reference_form_reaches_exactly_its_module(
    tmp_path: Path, statement: str, reached: bool
) -> None:
    here = _write_package(tmp_path, {"a": [statement], "b": []})

    files = generation._closure_files(here, ["a"])

    assert (here / "b.py" in files) is reached
    assert files == _reference_closure(here, ["a"])


def test_a_missing_root_or_imported_file_still_raises_generation_scope_missing(
    tmp_path: Path,
) -> None:
    here = _write_package(tmp_path, {"a": ["from . import b"], "b": []})

    with pytest.raises(GenerationError) as missing_root:
        generation._closure_files(here, ["a", "ghost"])
    assert missing_root.value.args[0] == "generation_scope_missing"

    (here / "b.py").unlink()
    # A name that is no longer a module is not followed, as in the reference.
    assert generation._closure_files(here, ["a"]) == (here / "a.py",)


def test_a_file_that_is_a_directory_is_a_missing_scope_file(tmp_path: Path) -> None:
    here = _write_package(tmp_path, {"a": []})
    (here / "b.py").mkdir()

    with pytest.raises(GenerationError) as error:
        generation._closure_files(here, ["a", "b"])

    assert error.value.args[0] == "generation_scope_missing"


def test_a_syntax_error_in_a_scope_file_still_raises(tmp_path: Path) -> None:
    here = _write_package(tmp_path, {"a": ["from . import b"], "b": ["def ("]})

    with pytest.raises(SyntaxError):
        generation._closure_files(here, ["a"])

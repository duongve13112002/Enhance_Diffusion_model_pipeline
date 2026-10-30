"""Guard: no function-level import of a test module that defines module-level ``@given`` tests.

Importing such a module for the first time inside a running ``@given`` body registers its
``@given`` tests while Hypothesis is mid-run and fails the ``nested_given`` check, so the failure
depends on import order and shard (CI run 41012752892, fixed once in ``b41537a4``). The rule is
structural: such an import belongs at module level, or the helper moves into ``tests/support/``.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests"

# Only a site proven unreachable from any @given body may be listed, with the reason. Empty: the
# 2026-10-30 sweep moved every site to module level.
ALLOWLIST: dict[tuple[str, str], str] = {}


def _module_path(module: str) -> Path:
    return ROOT / (module.replace(".", "/") + ".py")


def _is_given(decorator: ast.expr) -> bool:
    target = decorator.func if isinstance(decorator, ast.Call) else decorator
    if isinstance(target, ast.Name):
        return target.id == "given"
    return isinstance(target, ast.Attribute) and target.attr == "given"


def defines_given(module: str, cache: dict[str, bool]) -> bool:
    """True when the module's top level (or a top-level class) holds a ``@given`` function."""

    if module not in cache:
        path = _module_path(module)
        found = False
        if path.is_file():
            tree = ast.parse(path.read_text(encoding="utf-8"))
            scopes: list[list[ast.stmt]] = [tree.body]
            scopes += [node.body for node in tree.body if isinstance(node, ast.ClassDef)]
            found = any(
                isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
                and any(_is_given(item) for item in node.decorator_list)
                for body in scopes
                for node in body
            )
        cache[module] = found
    return cache[module]


def _imported_modules(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
        # ``from tests.unit import test_x`` imports the module test_x as well.
        return [node.module, *(f"{node.module}.{alias.name}" for alias in node.names)]
    return []


def lazy_given_imports(source: str, cache: dict[str, bool]) -> list[tuple[str, int]]:
    """(module, line) of every function-level import of a test module defining ``@given``."""

    found: list[tuple[str, int]] = []
    for function in ast.walk(ast.parse(source)):
        if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        for node in ast.walk(function):
            for module in _imported_modules(node):
                if module.startswith("tests.") and defines_given(module, cache):
                    found.append((module, node.lineno))
    return sorted(set(found))


def test_no_function_level_import_of_a_module_that_defines_given() -> None:
    cache: dict[str, bool] = {}
    offenders: list[str] = []
    for path in sorted(TESTS.rglob("*.py")):
        relative = path.relative_to(ROOT).as_posix()
        for module, line in lazy_given_imports(path.read_text(encoding="utf-8"), cache):
            if (relative, module) not in ALLOWLIST:
                offenders.append(f"{relative}:{line} imports {module} inside a function")
    assert not offenders, "move to module level (nested_given):\n" + "\n".join(offenders)


def test_the_allowlist_names_only_existing_sites_with_a_reason() -> None:
    cache: dict[str, bool] = {}
    for (relative, module), reason in ALLOWLIST.items():
        source = (ROOT / relative).read_text(encoding="utf-8")
        assert reason.strip()
        assert module in {name for name, _ in lazy_given_imports(source, cache)}


def test_the_scan_flags_a_lazy_import_and_accepts_a_module_level_one() -> None:
    cache = {"tests.unit.test_with_given": True, "tests.unit.test_plain": False}
    lazy = "def helper():\n    from tests.unit.test_with_given import thing\n    return thing\n"
    plain = "def helper():\n    from tests.unit.test_plain import thing\n    return thing\n"
    top = "from tests.unit.test_with_given import thing\n\n\ndef helper():\n    return thing\n"
    package = "def helper():\n    from tests.unit import test_with_given\n"
    assert lazy_given_imports(lazy, cache) == [("tests.unit.test_with_given", 2)]
    assert lazy_given_imports(package, cache) == [("tests.unit.test_with_given", 2)]
    assert lazy_given_imports(plain, cache) == []
    assert lazy_given_imports(top, cache) == []


def test_the_given_detector_reads_both_spellings() -> None:
    plain = ast.parse("@given(x)\ndef t(x): ...").body[0]
    dotted = ast.parse("@hypothesis.given(x)\ndef t(x): ...").body[0]
    other = ast.parse("@settings()\ndef t(x): ...").body[0]
    assert isinstance(plain, ast.FunctionDef) and _is_given(plain.decorator_list[0])
    assert isinstance(dotted, ast.FunctionDef) and _is_given(dotted.decorator_list[0])
    assert isinstance(other, ast.FunctionDef) and not _is_given(other.decorator_list[0])

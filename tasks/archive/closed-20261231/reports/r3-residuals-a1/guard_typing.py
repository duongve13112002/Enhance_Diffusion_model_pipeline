"""Type-check the exact new hook without traversing the legacy fixture import graph."""

from __future__ import annotations

import ast
import shutil

from check import ROOT, SCRATCH, run


def main() -> None:
    copy = SCRATCH / "guard-types"
    copy.mkdir()
    source = (ROOT / "tests/conftest.py").read_text(encoding="utf-8")
    node = next(
        item
        for item in ast.parse(source).body
        if isinstance(item, ast.FunctionDef) and item.name == "pytest_configure"
    )
    assert node.end_lineno is not None
    exact = "\n".join(source.splitlines()[node.lineno - 2 : node.end_lineno])
    hook = copy / "safety_hook.py"
    hook.write_text("import pytest\n\n" + exact + "\n", encoding="utf-8")
    test = copy / "test_pytest_safety.py"
    shutil.copyfile(ROOT / "tests/unit/test_pytest_safety.py", test)
    raise SystemExit(
        run(
            "mypy-safety-exact",
            ["-m", "mypy", "--config-file", "pyproject.toml", str(hook), str(test)],
        )
    )


if __name__ == "__main__":
    main()

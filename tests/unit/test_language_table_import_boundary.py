"""Decision 731 keeps test-only tables outside direct application imports."""

from __future__ import annotations

import ast

from tests.support.source_root import source_root


def test_runtime_does_not_import_test_only_tables() -> None:
    source = source_root()
    violations = []
    for path in sorted((source / "image_correction").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                modules = [node.module]
            else:
                continue
            for module in modules:
                if module.partition(".")[0] == "tests":
                    violations.append((path.relative_to(source), node.lineno, module))
    assert not violations, violations

"""AST inventory of the numeric ``le=`` caps in the runtime source (R3-CONFIG-CLEANUP, A0).

A cap is any call of ``src/image_correction/**/*.py`` that passes the keyword ``le`` (``Field``,
``conint``, a local helper). The scan is purely syntactic and stable under line shifts: a row is
identified by file, enclosing scope, field name, cap expression and its ordinal among identical
rows, never by a line number. ``tests/unit/test_le_cap_ratchet.py`` compares the scan with the
reviewed classification in ``tests/support/le_cap_inventory.json``.
"""

from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

CAP_KEYWORD = "le"
ANNOTATION_LIMIT = 60


@dataclass(frozen=True)
class Cap:
    """One ``le=`` keyword found in the source."""

    key: str
    file: str
    scope: str
    field: str
    callee: str
    value: str
    bounds: str
    annotation: str


def source_files(source: Path) -> list[Path]:
    """Every runtime module under ``source / image_correction``, in a stable order."""

    package = source / "image_correction"
    return sorted(path for path in package.rglob("*.py") if "__pycache__" not in path.parts)


class _Collector(ast.NodeVisitor):
    def __init__(self) -> None:
        self.scopes: list[str] = []
        self.targets: list[tuple[str, str]] = []
        self.rows: list[tuple[str, str, str, str, str, str]] = []

    def _scoped(self, node: ast.AST, name: str) -> None:
        self.scopes.append(name)
        self.generic_visit(node)
        self.scopes.pop()

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._scoped(node, node.name)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._scoped(node, node.name)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._scoped(node, node.name)

    def visit_arg(self, node: ast.arg) -> None:
        if node.annotation is not None:
            self.targets.append((node.arg, ast.unparse(node.annotation)))
            self.visit(node.annotation)
            self.targets.pop()

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        name = node.target.id if isinstance(node.target, ast.Name) else ast.unparse(node.target)
        self.targets.append((name, ast.unparse(node.annotation)))
        self.generic_visit(node)
        self.targets.pop()

    def visit_Assign(self, node: ast.Assign) -> None:
        names = [t.id for t in node.targets if isinstance(t, ast.Name)]
        self.targets.append((",".join(names) or "-", ""))
        self.generic_visit(node)
        self.targets.pop()

    def visit_Call(self, node: ast.Call) -> None:
        cap = next((kw for kw in node.keywords if kw.arg == CAP_KEYWORD), None)
        if cap is not None:
            field, annotation = self.targets[-1] if self.targets else ("-", "")
            bounds = ",".join(
                f"{kw.arg}={ast.unparse(kw.value)}"
                for kw in node.keywords
                if kw.arg in {"ge", "gt", "lt"}
            )
            self.rows.append(
                (
                    ".".join(self.scopes) or "<module>",
                    field,
                    ast.unparse(node.func),
                    ast.unparse(cap.value),
                    bounds,
                    annotation[:ANNOTATION_LIMIT],
                )
            )
        self.generic_visit(node)


def scan_modules(modules: Iterable[tuple[str, str]]) -> list[Cap]:
    """Caps of ``(relative path, source text)`` pairs, keyed and ordered deterministically."""

    caps: list[Cap] = []
    seen: Counter[str] = Counter()
    for relative, text in modules:
        collector = _Collector()
        collector.visit(ast.parse(text, filename=relative))
        for scope, field, callee, value, bounds, annotation in collector.rows:
            base = f"{relative}::{scope}::{field}::{value}"
            seen[base] += 1
            key = base if seen[base] == 1 else f"{base}#{seen[base]}"
            caps.append(Cap(key, relative, scope, field, callee, value, bounds, annotation))
    return caps


def scan(source: Path) -> list[Cap]:
    """Every ``le=`` cap of the runtime source under ``source``."""

    return scan_modules(
        (path.relative_to(source).as_posix(), path.read_text(encoding="utf-8"))
        for path in source_files(source)
    )

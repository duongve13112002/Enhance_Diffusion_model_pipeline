"""AST inventory of the other numeric bounds and defaults (R3-CONFIG-CLEANUP, A4; decision 457).

``le_cap_scan`` covers ``le=`` in ``src/image_correction``. The A4 scope adds three more places
where a source constant can pin a user or deployment choice:

* ``src-lt``: ``lt=`` or the positional ``annotated_types.Lt(x)`` in ``src/image_correction``
  (an exclusive ceiling);
* ``scripts-cap``: ``le=``, ``lt=``, ``maximum=`` and the positional ``Le(x)``/``Lt(x)`` in
  ``scripts/`` (operator tools);
* ``default-number``: a numeric literal passed as ``default=`` to ``Field`` (a hidden default
  of a validated model; a missing profile value would be filled silently).

The scan is syntactic and stable under line shifts: a row is keyed by kind, file, scope, field,
value and the ordinal among identical rows. ``tests/unit/test_bound_scope_ratchet.py`` compares it
with ``tests/support/bound_scope_inventory.json``.
"""

from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from tests.support.le_cap_scan import BOUND_KEYWORDS, MAXIMUM_KEYWORD, callee_name
from tests.support.runtime_scan_scope import _files as scoped_files
from tests.support.runtime_scan_scope import relative_name, source_files

KINDS = ("src-lt", "scripts-cap", "default-number")
ANNOTATION_LIMIT = 60


@dataclass(frozen=True)
class Bound:
    """One bound or numeric default found in the source."""

    key: str
    kind: str
    file: str
    scope: str
    field: str
    keyword: str
    value: str
    annotation: str
    call: str


def _is_number(node: ast.expr) -> bool:
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
        return _is_number(node.operand)
    return (
        isinstance(node, ast.Constant)
        and isinstance(node.value, int | float)
        and not isinstance(node.value, bool)
    )


class _Collector(ast.NodeVisitor):
    def __init__(self, kind: str) -> None:
        self.kind = kind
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

    def _wanted(self, node: ast.Call) -> list[tuple[str, str]]:
        """``(keyword, expression)`` pairs of this kind that the call passes."""

        callee = callee_name(node)
        if self.kind == "default-number":
            if callee not in {"Field", "add_argument"}:
                return []
            return [
                ("default", ast.unparse(kw.value))
                for kw in node.keywords
                if kw.arg == "default" and _is_number(kw.value)
            ]
        names = {"lt"} if self.kind == "src-lt" else {"le", "lt", MAXIMUM_KEYWORD, *BOUND_KEYWORDS}
        wanted = [(str(kw.arg), ast.unparse(kw.value)) for kw in node.keywords if kw.arg in names]
        # annotated_types.Le(5) / Lt(5): the bound is positional (R3-RESIDUAL-P3).
        positional = {"Lt"} if self.kind == "src-lt" else {"Le", "Lt"}
        if callee in positional and node.args:
            wanted.append((callee, ast.unparse(node.args[0])))
        return wanted

    def visit_Call(self, node: ast.Call) -> None:
        for keyword, value in self._wanted(node):
            field, annotation = self.targets[-1] if self.targets else ("-", "")
            self.rows.append(
                (
                    ".".join(self.scopes) or "<module>",
                    field,
                    keyword,
                    value,
                    annotation[:ANNOTATION_LIMIT],
                    ast.unparse(node),
                )
            )
        self.generic_visit(node)


def scan_modules(kind: str, modules: Iterable[tuple[str, str]]) -> list[Bound]:
    """Bounds of ``(relative path, source text)`` pairs, keyed and ordered deterministically."""

    found: list[Bound] = []
    seen: Counter[str] = Counter()
    for relative, text in modules:
        collector = _Collector(kind)
        collector.visit(ast.parse(text, filename=relative))
        for scope, field, keyword, value, annotation, call in collector.rows:
            base = f"{kind}::{relative}::{scope}::{field}::{keyword}={value}"
            seen[base] += 1
            key = base if seen[base] == 1 else f"{base}#{seen[base]}"
            found.append(Bound(key, kind, relative, scope, field, keyword, value, annotation, call))
    return found


def _files(root: Path) -> list[Path]:
    return scoped_files(root, frozenset({".py"}))


def scan(repository: Path) -> list[Bound]:
    """Every bound of the three kinds under ``repository`` (``src`` and ``scripts``)."""

    source = repository / "src"
    package = source / "image_correction"
    found: list[Bound] = []
    for kind, base, _anchor in (
        ("src-lt", package, source),
        ("scripts-cap", repository, repository),
        ("default-number", package, source),
    ):
        found += scan_modules(
            kind,
            (
                (relative_name(path, source), path.read_text(encoding="utf-8"))
                for path in (
                    source_files(source)
                    if kind in {"scripts-cap", "default-number"}
                    else _files(base)
                )
                if kind != "scripts-cap" or not path.is_relative_to(source)
            ),
        )
    return found

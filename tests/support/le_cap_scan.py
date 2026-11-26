"""AST inventory of the numeric ``le=`` caps in the runtime source (R3-CONFIG-CLEANUP, A0).

A cap is any call of ``src/image_correction/**/*.py`` that passes the keyword ``le`` (``Field``,
``conint``, a local helper), the keyword ``maximum`` (a validation helper) or the positional
``annotated_types.Le(x)``. The scan is purely syntactic and stable under line shifts: a row is
identified by file, enclosing scope, field name, cap expression and its ordinal among identical
rows, never by a line number. ``tests/unit/test_le_cap_ratchet.py`` compares the scan with the
reviewed classification in ``tests/support/le_cap_inventory.json``.
"""

from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from tests.support.ast_bindings import (
    Bindings,
    Refusal,
    StarSource,
    project_reader,
    project_star_source,
)
from tests.support.runtime_scan_scope import source_files as scoped_source_files

CAP_KEYWORD = "le"
# Other spellings of an inclusive upper bound (R3-RESIDUAL-P3): the ``maximum=`` keyword of a
# local validation helper, and the positional ``annotated_types.Le(5)``. ``Le(le=5)`` and
# ``Interval(le=5)`` are keyword ``le`` calls and need no special case. ``pydantic.Field`` takes
# only ``default`` positionally (pydantic 2.13 signature), so no positional ``Field`` bound exists.
MAXIMUM_KEYWORD = "maximum"
POSITIONAL_CAP_CALLEES = frozenset({"Le"})
BOUND_KEYWORDS = frozenset({"max_length", "max_bytes", "max_items", "high", "low"})
ANNOTATION_LIMIT = 60


def callee_name(node: ast.Call) -> str:
    """Last dotted segment of the called name (``annotated_types.Le`` -> ``Le``)."""

    return ast.unparse(node.func).rsplit(".", 1)[-1]


def cap_values(node: ast.Call) -> list[str]:
    """The inclusive upper bounds a call passes, as keyed text.

    A plain ``le=`` keeps its expression (the committed keys stay valid); the other spellings
    carry their form (``maximum=1000``, ``Le(5)``) so that a key never collides with an ``le``.
    """

    values = [ast.unparse(kw.value) for kw in node.keywords if kw.arg == CAP_KEYWORD]
    values += [
        f"{MAXIMUM_KEYWORD}={ast.unparse(kw.value)}"
        for kw in node.keywords
        if kw.arg == MAXIMUM_KEYWORD
    ]
    values += [
        f"{kw.arg}={ast.unparse(kw.value)}" for kw in node.keywords if kw.arg in BOUND_KEYWORDS
    ]
    if callee_name(node) in POSITIONAL_CAP_CALLEES and node.args:
        values.append(f"{callee_name(node)}({ast.unparse(node.args[0])})")
    return values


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
    line: int
    call: str
    binding_evidence: tuple[str, ...]
    # Names read by the call that no binding form defines: the witness refuses such a row.
    unbound: tuple[str, ...] = ()
    # Why each refused name has no single proven binding (form and line).
    refusals: tuple[Refusal, ...] = ()


def source_files(source: Path) -> list[Path]:
    """Every runtime module under ``source / image_correction``, in a stable order."""

    package = source / "image_correction"
    return [path for path in scoped_source_files(source) if path.is_relative_to(package)]


class _Collector(ast.NodeVisitor):
    def __init__(self, tree: ast.Module, star_source: StarSource | None = None) -> None:
        self.scopes: list[str] = []
        self.targets: list[tuple[str, str]] = []
        self.bindings = Bindings(tree, star_source)
        self.rows: list[
            tuple[
                str,
                str,
                str,
                str,
                str,
                str,
                int,
                str,
                tuple[str, ...],
                tuple[str, ...],
                tuple[Refusal, ...],
            ]
        ] = []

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
        values = cap_values(node)
        if not values:
            self.generic_visit(node)
            return
        operands = [
            kw.value
            for kw in node.keywords
            if kw.arg in {CAP_KEYWORD, MAXIMUM_KEYWORD, *BOUND_KEYWORDS}
        ]
        if callee_name(node) in POSITIONAL_CAP_CALLEES and node.args:
            operands.append(node.args[0])
        # Ambiguous candidates stay in, so changing any same-named owner also stales the witness.
        bindings, unbound, refusals = self.bindings.explain(node.func, *operands)
        call = ast.unparse(node)
        for value in values:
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
                    value,
                    bounds,
                    annotation,
                    node.lineno,
                    call,
                    bindings,
                    unbound,
                    refusals,
                )
            )
        self.generic_visit(node)


def scan_modules(
    modules: Iterable[tuple[str, str]], read: Callable[[str], bytes | None] | None = None
) -> list[Cap]:
    """Caps of ``(relative path, source text)`` pairs, keyed and ordered deterministically.

    A star import binds to the given modules first, then to ``read`` (project files by relative
    path); a star source found in neither is a hard error.
    """

    pairs = list(modules)
    given = {relative: text.encode("utf-8") for relative, text in pairs}

    def project(relative: str) -> bytes | None:
        if relative in given:
            return given[relative]
        return read(relative) if read is not None else None

    caps: list[Cap] = []
    seen: Counter[str] = Counter()
    for relative, text in pairs:
        tree = ast.parse(text, filename=relative)
        collector = _Collector(tree, project_star_source(relative, project))
        collector.visit(tree)
        for (
            scope,
            field,
            callee,
            value,
            bounds,
            annotation,
            line,
            call,
            bindings,
            unbound,
            refusals,
        ) in collector.rows:
            base = f"{relative}::{scope}::{field}::{value}"
            seen[base] += 1
            key = base if seen[base] == 1 else f"{base}#{seen[base]}"
            caps.append(
                Cap(
                    key,
                    relative,
                    scope,
                    field,
                    callee,
                    value,
                    bounds,
                    annotation[:ANNOTATION_LIMIT],
                    line,
                    call,
                    (annotation, *bindings),
                    unbound,
                    refusals,
                )
            )
    return caps


def scan(source: Path) -> list[Cap]:
    """Every ``le=`` cap of the runtime source under ``source``."""

    return scan_modules(
        (
            (path.relative_to(source).as_posix(), path.read_text(encoding="utf-8"))
            for path in source_files(source)
        ),
        project_reader(source),
    )

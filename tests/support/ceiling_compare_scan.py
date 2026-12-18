"""AST scan of comparisons against a numeric limit in the runtime source (G9a, G9b, gate 4).

``le_cap_scan`` and ``bound_scan`` cover ``le=``/``lt=`` in field declarations (any expression,
a name included). A ceiling can also be written as code: ``if value > 600``,
``2 <= slots <= 16``, ``len(items) > 66``, ``len(data) > 1 << 20``, or through a named constant:
``len(raw) > MAX_PAYLOAD_BYTES``. This scan finds every chained or single ``<``, ``<=``, ``>``,
``>=`` comparison in ``src/image_correction`` that has

* a numeric literal operand (constant folded: ``2 ** 63 - 1`` and ``1 << 20`` count) other than
  the structural ones, reported as the pair (file, unparsed comparison; a repeat is a multiset);
* or an operand that mentions a numeric module- or class-level constant (``NAME = 4096``, folded
  from earlier constants) whose value is not structural, reported once per file as
  ``NAME=value`` (every value when two modules define the name differently), so a named limit
  cannot hide behind its name and a changed value needs a new review.

Structural values, not reported: integers ``0``, ``1``, ``-1`` and ``2`` (emptiness, sign, a
pair or a minimum of two) and the floats ``0.0``, ``1.0``, ``-1.0`` (a ratio's own range).
Everything else is a limit someone chose, so it needs a reviewed row (class and reason) in
``tests/fixtures/ceiling_compare_registry.json``. The scan is syntactic and stable under line
shifts.
"""

from __future__ import annotations

import ast
import operator
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path

from tests.support.runtime_scan_scope import relative_name, source_files

ORDER_OPS = (ast.Lt, ast.LtE, ast.Gt, ast.GtE)
STRUCTURAL_INTS = frozenset({0, 1, -1, 2})
STRUCTURAL_FLOATS = frozenset({0.0, 1.0, -1.0})
_BINARY: dict[type[ast.operator], Callable[[int | float, int | float], int | float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Pow: operator.pow,
    ast.FloorDiv: operator.floordiv,
    ast.LShift: operator.lshift,
}
POWER_LIMIT = 4096
Constants = Mapping[str, frozenset[int | float]]


def numeric_value(
    node: ast.expr, names: Mapping[str, int | float] | None = None
) -> int | float | None:
    """The value of a literal numeric expression, or ``None`` when it is anything else.

    ``names`` maps a constant's name to its value; a ``Name`` found there folds to it.
    """

    if isinstance(node, ast.Name) and names is not None:
        return names.get(node.id)
    if isinstance(node, ast.Constant):
        value = node.value
        if isinstance(value, bool) or not isinstance(value, int | float):
            return None
        return value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
        inner = numeric_value(node.operand, names)
        if inner is None:
            return None
        return -inner if isinstance(node.op, ast.USub) else inner
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        left, right = numeric_value(node.left, names), numeric_value(node.right, names)
        if left is None or right is None:
            return None
        if isinstance(node.op, ast.Pow | ast.LShift) and abs(right) > POWER_LIMIT:
            return None
        if isinstance(node.op, ast.LShift) and (type(left) is not int or type(right) is not int):
            return None
        if isinstance(node.op, ast.LShift) and right < 0:
            return None
        if isinstance(node.op, ast.FloorDiv) and right == 0:
            return None
        return _BINARY[type(node.op)](left, right)
    return None


def is_limit(value: int | float) -> bool:
    """True when the literal is a chosen limit, not a structural 0, 1, -1 or 2."""

    if isinstance(value, float):
        return value not in STRUCTURAL_FLOATS
    return value not in STRUCTURAL_INTS


def is_constant_name(name: str) -> bool:
    """True for an upper-case constant name (``MAX_BYTES``, ``_LIMIT``), the project convention."""

    stripped = name.lstrip("_")
    return bool(stripped) and stripped.isupper()


def module_constants(text: str, filename: str = "<module>") -> dict[str, int | float]:
    """Numeric constants a module (or a class body in it) assigns by an upper-case name.

    A value folds from earlier constants of the same module (``B = A * 2``). A name assigned twice
    keeps its last value; the package table (``package_constants``) keeps every one.
    """

    tree = ast.parse(text, filename=filename)
    assigned: list[tuple[str, ast.expr]] = []
    bodies: list[list[ast.stmt]] = [tree.body]
    bodies.extend(node.body for node in ast.walk(tree) if isinstance(node, ast.ClassDef))
    for body in bodies:
        for statement in body:
            if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
                target, value = statement.targets[0], statement.value
            elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
                target, value = statement.target, statement.value
            else:
                continue
            if isinstance(target, ast.Name) and is_constant_name(target.id):
                assigned.append((target.id, value))
    known: dict[str, int | float] = {}
    for _ in range(3):
        for name, value in assigned:
            number = numeric_value(value, known)
            if number is not None:
                known[name] = number
    return known


def package_constants(modules: Iterable[tuple[str, str]]) -> Constants:
    """Every value each constant name takes anywhere in the package (a name may repeat)."""

    values: dict[str, set[int | float]] = {}
    for relative, text in modules:
        for name, value in module_constants(text, relative).items():
            values.setdefault(name, set()).add(value)
    return {name: frozenset(found) for name, found in values.items()}


def _mentioned_names(node: ast.expr) -> Iterable[str]:
    """Constant names an operand mentions through plain arithmetic (not inside a call)."""

    if isinstance(node, ast.Name) and is_constant_name(node.id):
        yield node.id
    elif isinstance(node, ast.Attribute) and is_constant_name(node.attr):
        yield node.attr
    elif isinstance(node, ast.BinOp):
        yield from _mentioned_names(node.left)
        yield from _mentioned_names(node.right)
    elif isinstance(node, ast.UnaryOp):
        yield from _mentioned_names(node.operand)


def scoped_expressions(
    text: str, filename: str = "<module>"
) -> dict[tuple[str, str], list[ast.Compare | ast.Call]]:
    """Every comparison and call of a module under ``(qualified scope, unparsed text)``.

    The scope is the dotted chain of enclosing classes and functions (``<module>`` at top level).
    A reviewed row binds to this pair, never to a line or column, so an edit elsewhere in the file
    moves nothing; a statement moved to another scope or changed in its text needs a new review.
    """

    found: dict[tuple[str, str], list[ast.Compare | ast.Call]] = {}
    stack: list[tuple[ast.AST, tuple[str, ...]]] = [(ast.parse(text, filename=filename), ())]
    while stack:
        parent, scope = stack.pop()
        for child in ast.iter_child_nodes(parent):
            inner = scope
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                inner = (*scope, child.name)
            if isinstance(child, ast.Compare | ast.Call):
                key = (".".join(scope) or "<module>", ast.unparse(child))
                found.setdefault(key, []).append(child)
            stack.append((child, inner))
    return found


def named_site(name: str, values: frozenset[int | float]) -> str:
    """``NAME=value`` (``NAME=a|b`` when the package defines it with two values), sorted."""

    return f"{name}=" + "|".join(str(value) for value in sorted(values))


def scan_module(
    text: str, filename: str = "<module>", constants: Constants | None = None
) -> list[str]:
    """The limits one module compares against, in tree order: first every comparison with a
    literal limit (unparsed), then once each ``NAME=value`` of a limit-valued named constant.

    ``constants`` is the package table; by default only this module's own constants are known.
    """

    table: Constants = (
        {name: frozenset({value}) for name, value in module_constants(text, filename).items()}
        if constants is None
        else constants
    )
    found: list[str] = []
    named: dict[str, str] = {}
    for node in ast.walk(ast.parse(text, filename=filename)):
        clamp = (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name | ast.Attribute)
            and (node.func.id if isinstance(node.func, ast.Name) else node.func.attr)
            in {"min", "max"}
            and len(node.args) > 1
        )
        if isinstance(node, ast.Compare) and all(isinstance(op, ORDER_OPS) for op in node.ops):
            parts = (node.left, *node.comparators)
        elif clamp and isinstance(node, ast.Call):
            parts = tuple(node.args)
        else:
            continue
        values = [numeric_value(part) for part in parts]
        if any(value is not None and (clamp or is_limit(value)) for value in values):
            found.append(ast.unparse(node))
        for part in parts:
            for name in _mentioned_names(part):
                known = table.get(name)
                if known and (clamp or any(is_limit(value) for value in known)):
                    named.setdefault(name, named_site(name, known))
    return [*found, *named.values()]


def scan_modules(modules: Iterable[tuple[str, str]]) -> Counter[tuple[str, str]]:
    """Multiset of ``(relative path, site)`` over ``(relative path, source text)`` pairs."""

    pairs = list(modules)
    table = package_constants(pairs)
    found: Counter[tuple[str, str]] = Counter()
    for relative, text in pairs:
        for site in scan_module(text, relative, table):
            found[(relative, site)] += 1
    return found


def scan(source: Path) -> Counter[tuple[str, str]]:
    return scan_modules(
        (relative_name(path, source), path.read_text(encoding="utf-8"))
        for path in source_files(source)
    )

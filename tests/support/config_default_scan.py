"""AST scan of hidden defaults in the runtime profile models (G9a, gate 3).

A profile that leaves a field out must be refused, not completed from a value in source
(CLAUDE.md section 5, decision 315). Three syntactic shapes hide such a value:

* ``default-name``: a module-level ``DEFAULT_*`` (or ``_DEFAULT_*``) constant, the usual carrier of
  a material default;
* ``exclude-if``: an ``exclude_if`` predicate that is not a pure absence test (``is None``,
  ``is False``, ``not value``). A predicate that compares with a real value drops an explicit
  setting from the dump, so the setting seems absent although the source still supplies it;
* ``field-default``: a field of a ``config.py`` class whose default is neither an absence marker
  (``None``, an empty tuple, list or dict) nor a factory of one. G9b widens this to every other
  module of the package, where only a literal that carries a choice counts (a number other than 0
  and 1, arithmetic over numbers, a non-empty string or a tuple of literals): a service
  configuration, limit or contract defined outside ``config.py`` hides a deployment choice the
  same way.

A scan row is identified by kind, file, enclosing class, field and the unparsed default, never by a
line number. ``tests/unit/test_config_hidden_defaults.py`` compares the scan with the reviewed
classification in ``tests/fixtures/config_default_registry.json``.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from tests.support.runtime_scan_scope import relative_name, source_files

DEFAULT_NAME = re.compile(r"^_?DEFAULT_")
ABSENCE_MARKERS = frozenset({"None", "()", "[]", "{}", "dict", "list", "tuple", "set", "frozenset"})
FIELD_DEFAULT_FILES = ("image_correction/config.py",)
# ``False`` scans no field, ``True`` or ``"all"`` every non-absent default (the profile models),
# ``"values"`` only a literal that carries a choice (every other module, see ``is_value_default``).
FieldMode = bool | Literal["all", "values"]


@dataclass(frozen=True)
class Finding:
    """One hidden-default shape found in the source."""

    key: str
    kind: str
    file: str
    scope: str
    field: str
    default: str


def _is_absence_test(expression: ast.expr, parameter: str) -> bool:
    """``value is None``, ``value is False`` or ``not value`` on the predicate's own argument."""

    if isinstance(expression, ast.UnaryOp) and isinstance(expression.op, ast.Not):
        return isinstance(expression.operand, ast.Name) and expression.operand.id == parameter
    if (
        isinstance(expression, ast.Compare)
        and len(expression.ops) == 1
        and isinstance(expression.ops[0], ast.Is)
        and isinstance(expression.left, ast.Name)
        and expression.left.id == parameter
    ):
        comparator = expression.comparators[0]
        return isinstance(comparator, ast.Constant) and comparator.value in (None, False)
    return False


def _predicate_is_absence_only(predicate: ast.expr, functions: dict[str, ast.FunctionDef]) -> bool:
    if isinstance(predicate, ast.Lambda):
        arguments = predicate.args.args
        return len(arguments) == 1 and _is_absence_test(predicate.body, arguments[0].arg)
    if isinstance(predicate, ast.Name) and predicate.id in functions:
        function = functions[predicate.id]
        body = [
            statement
            for statement in function.body
            if not (
                isinstance(statement, ast.Expr)
                and isinstance(statement.value, ast.Constant)
                and isinstance(statement.value.value, str)
            )
        ]
        arguments = function.args.args
        return (
            len(arguments) == 1
            and len(body) == 1
            and isinstance(body[0], ast.Return)
            and body[0].value is not None
            and _is_absence_test(body[0].value, arguments[0].arg)
        )
    return False


def _is_numeric_expression(node: ast.expr) -> bool:
    """Arithmetic over number literals only (``4 * 1024 * 1024``)."""

    if isinstance(node, ast.BinOp):
        return _is_numeric_expression(node.left) and _is_numeric_expression(node.right)
    return (
        isinstance(node, ast.Constant)
        and isinstance(node.value, (int, float))
        and not isinstance(node.value, bool)
    )


def is_value_default(default: ast.expr) -> bool:
    """A literal default that carries a choice: a number, text or a tuple of them.

    Outside ``config.py`` a class is a dataclass or model of any kind, so the shapes that are
    almost never a deployment choice stay out: booleans, the structural numbers 0 and 1 (counters,
    flags, ratios at their extreme), the empty string, factories, lambdas and bare names. A bare
    name or enum member refers to a named constant, which is classified where it is defined and,
    when compared, by the ceiling scan.
    """

    if isinstance(default, ast.Constant):
        value = default.value
        if isinstance(value, bool) or value is None:
            return False
        if isinstance(value, (int, float)):
            return value not in (0, 1, -1)
        return isinstance(value, str) and value != ""
    if isinstance(default, ast.UnaryOp) and isinstance(default.op, (ast.USub, ast.UAdd)):
        return is_value_default(default.operand)
    if isinstance(default, ast.BinOp):
        return _is_numeric_expression(default)
    if isinstance(default, ast.Tuple):
        return bool(default.elts) and all(isinstance(item, ast.Constant) for item in default.elts)
    return False


def _field_default(value: ast.expr) -> ast.expr | None:
    """The default expression of an annotated assignment value, ``None`` when it has none."""

    if isinstance(value, ast.Call) and ast.unparse(value.func).rsplit(".", 1)[-1] == "Field":
        for keyword in value.keywords:
            if keyword.arg in ("default", "default_factory"):
                return keyword.value
        return value.args[0] if value.args else None
    return value


class _Collector(ast.NodeVisitor):
    def __init__(
        self, file: str, with_fields: FieldMode, functions: dict[str, ast.FunctionDef]
    ) -> None:
        self.file = file
        self.with_fields = with_fields
        self.functions = functions
        self.scopes: list[str] = []
        self.rows: list[tuple[str, str, str, str]] = []

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.scopes.append(node.name)
        self.generic_visit(node)
        self.scopes.pop()

    def _in_function(self, node: ast.AST) -> None:
        self.scopes.append("<function>")
        if self.file.startswith("scripts/") and isinstance(
            node, ast.FunctionDef | ast.AsyncFunctionDef
        ):
            positional = [*node.args.posonlyargs, *node.args.args]
            defaults = list(
                zip(
                    positional[len(positional) - len(node.args.defaults) :],
                    node.args.defaults,
                    strict=True,
                )
            )
            defaults.extend(
                (argument, default)
                for argument, default in zip(
                    node.args.kwonlyargs, node.args.kw_defaults, strict=True
                )
                if default is not None
            )
            for argument, default in defaults:
                if is_value_default(default):
                    self.rows.append(("function-default", node.name, argument.arg, _text(default)))
        self.generic_visit(node)
        self.scopes.pop()

    visit_FunctionDef = _in_function  # noqa: N815 (ast.NodeVisitor dispatches by this name)
    visit_AsyncFunctionDef = _in_function  # noqa: N815

    def _name_row(self, name: str, value: ast.expr | None) -> None:
        if DEFAULT_NAME.match(name) and "<function>" not in self.scopes:
            self.rows.append(
                ("default-name", ".".join(self.scopes) or "<module>", name, _text(value))
            )

    def visit_Assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            if isinstance(target, ast.Name):
                self._name_row(target.id, node.value)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if isinstance(node.target, ast.Name):
            self._name_row(node.target.id, node.value)
            self._field_row(node)
        self.generic_visit(node)

    def _field_row(self, node: ast.AnnAssign) -> None:
        if not self.with_fields or node.value is None or not isinstance(node.target, ast.Name):
            return
        if not self.scopes or "<function>" in self.scopes or node.target.id.isupper():
            return
        if ast.unparse(node.annotation).startswith("ClassVar"):
            return
        default = _field_default(node.value)
        if default is None or ast.unparse(default) in ABSENCE_MARKERS:
            return
        if self.with_fields == "values" and not is_value_default(default):
            return
        self.rows.append(
            ("field-default", ".".join(self.scopes), node.target.id, ast.unparse(default))
        )

    def visit_Call(self, node: ast.Call) -> None:
        if self.file.startswith("scripts/"):
            callee = ast.unparse(node.func).rsplit(".", 1)[-1]
            if callee == "add_argument":
                for keyword in node.keywords:
                    if keyword.arg == "default" and is_value_default(keyword.value):
                        name = ast.unparse(node.args[0]) if node.args else "-"
                        self.rows.append(
                            (
                                "cli-default",
                                ".".join(self.scopes) or "<module>",
                                name,
                                _text(keyword.value),
                            )
                        )
            if (
                callee in {"sleep", "settimeout"}
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, int | float)
            ):
                self.rows.append(
                    (
                        "timing-literal",
                        ".".join(self.scopes) or "<module>",
                        callee,
                        _text(node.args[0]),
                    )
                )
        for keyword in node.keywords:
            if keyword.arg == "exclude_if" and not _predicate_is_absence_only(
                keyword.value, self.functions
            ):
                self.rows.append(
                    (
                        "exclude-if",
                        ".".join(self.scopes) or "<module>",
                        "-",
                        ast.unparse(keyword.value),
                    )
                )
        self.generic_visit(node)


def _text(value: ast.expr | None) -> str:
    return "" if value is None else ast.unparse(value)[:120]


def scan_module(text: str, file: str, *, with_fields: FieldMode) -> list[Finding]:
    """The hidden-default findings of one module, in tree order, keyed with an ordinal."""

    tree = ast.parse(text, filename=file)
    functions = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and not node.name.startswith("__")
    }
    collector = _Collector(file, with_fields, functions)
    collector.visit(tree)
    found: list[Finding] = []
    seen: dict[str, int] = {}
    for kind, scope, name, default in collector.rows:
        base = f"{kind}::{file}::{scope}::{name}"
        seen[base] = seen.get(base, 0) + 1
        key = base if seen[base] == 1 else f"{base}#{seen[base]}"
        found.append(Finding(key, kind, file, scope, name, default))
    return found


def scan(source: Path) -> list[Finding]:
    found: list[Finding] = []
    for path in source_files(source):
        relative = relative_name(path, source)
        found += scan_module(
            path.read_text(encoding="utf-8"),
            relative,
            with_fields="all" if relative in FIELD_DEFAULT_FILES else "values",
        )
    return found

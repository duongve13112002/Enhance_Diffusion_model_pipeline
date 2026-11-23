"""Module-wide owner evidence for the names and attributes an expression reads.

The ratchet witnesses bind a reviewed call or table statement to the source that defines its
owners. Every form that can bind a name is indexed by name (and, for attribute stores and class
members, by chain text and by ``.attr``): imports, assignments of every kind, loop and ``with``
targets, comprehension targets, ``except`` names, parameters (with defaults and annotations),
function and class definitions (body included), ``match`` captures and type parameters. The index is
deliberately name-based and ignores scope, so a changed owner of the same name stales every row that
reads it. A name with no candidate and no builtin meaning is reported as unbound so that the witness
refuses it instead of passing.
"""

from __future__ import annotations

import ast
import builtins
from collections import defaultdict

# Interpreter-provided names: builtins plus the module globals the import system sets that
# ``builtins`` does not list. None of them is defined by the source under review.
BUILTIN_NAMES = frozenset(dir(builtins)) | {"__file__", "__cached__", "__path__"}
STAR = "*"


def attribute_chain(node: ast.AST) -> str | None:
    """Text of a pure ``a.b.c`` chain, else ``None`` (calls and subscripts break a chain)."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    return ".".join([node.id, *reversed(parts)])


def _header(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda) -> str:
    """Decorators, name, parameters (defaults, annotations) and return type, without the body."""
    if isinstance(node, ast.Lambda):
        return ast.unparse(node)
    decorators = "".join(f"@{ast.unparse(item)}\n" for item in node.decorator_list)
    returns = f" -> {ast.unparse(node.returns)}" if node.returns is not None else ""
    return f"{decorators}def {node.name}({ast.unparse(node.args)}){returns}"


def _parameters(arguments: ast.arguments) -> list[ast.arg]:
    found = [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]
    return [*found, *(item for item in (arguments.vararg, arguments.kwarg) if item is not None)]


class Bindings:
    """Index of every binding form of one module, and the evidence an expression depends on."""

    def __init__(self, tree: ast.Module) -> None:
        self._index: dict[str, list[str]] = defaultdict(list)
        for node in ast.walk(tree):
            self._visit(node)

    def _add(self, key: str, text: str) -> None:
        self._index[key].append(text)

    def _store(self, target: ast.AST, text: str) -> None:
        """Bind every name, attribute chain and mutated subscript root a target stores to."""
        for child in ast.walk(target):
            if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
                self._add(child.id, text)
            elif isinstance(child, ast.Attribute) and isinstance(child.ctx, ast.Store):
                chain = attribute_chain(child)
                if chain is not None:
                    self._add(chain, text)
                self._add(f".{child.attr}", text)
            elif isinstance(child, ast.Subscript) and isinstance(child.ctx, ast.Store):
                root = child.value
                while isinstance(root, ast.Attribute | ast.Subscript):
                    root = root.value
                if isinstance(root, ast.Name):
                    self._add(root.id, text)

    def _visit(self, node: ast.AST) -> None:
        match node:
            case ast.Import() | ast.ImportFrom():
                text = ast.unparse(node)
                for alias in node.names:
                    name = alias.asname or alias.name.split(".")[0]
                    self._add(STAR if name == STAR else name, text)
            case ast.Assign() | ast.AnnAssign() | ast.AugAssign() | ast.NamedExpr():
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    self._store(target, ast.unparse(node))
            case ast.TypeAlias():
                self._store(node.name, ast.unparse(node))
            case ast.For() | ast.AsyncFor():
                self._store(
                    node.target, f"for {ast.unparse(node.target)} in {ast.unparse(node.iter)}"
                )
            case ast.withitem():
                if node.optional_vars is not None:
                    self._store(node.optional_vars, f"with {ast.unparse(node)}")
            case ast.comprehension():
                self._store(node.target, ast.unparse(node))
            case ast.ExceptHandler():
                if node.name:
                    kind = ast.unparse(node.type) if node.type is not None else ""
                    self._add(node.name, f"except {kind} as {node.name}")
            case ast.FunctionDef() | ast.AsyncFunctionDef():
                self._add(node.name, ast.unparse(node))
                for item in _parameters(node.args):
                    self._add(item.arg, _header(node))
            case ast.Lambda():
                for item in _parameters(node.args):
                    self._add(item.arg, ast.unparse(node))
            case ast.ClassDef():
                self._add(node.name, ast.unparse(node))
                for statement in node.body:
                    if isinstance(statement, ast.Assign | ast.AnnAssign):
                        targets = (
                            statement.targets
                            if isinstance(statement, ast.Assign)
                            else [statement.target]
                        )
                        for target in targets:
                            for child in ast.walk(target):
                                if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
                                    self._add(f".{child.id}", ast.unparse(statement))
                    elif isinstance(
                        statement, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef
                    ):
                        self._add(f".{statement.name}", ast.unparse(statement))
            case ast.Match():
                for case in node.cases:
                    text = f"match {ast.unparse(node.subject)}: case {ast.unparse(case.pattern)}"
                    for child in ast.walk(case.pattern):
                        if isinstance(child, ast.MatchAs | ast.MatchStar) and child.name:
                            self._add(child.name, text)
                        elif isinstance(child, ast.MatchMapping) and child.rest:
                            self._add(child.rest, text)
            case ast.TypeVar() | ast.ParamSpec() | ast.TypeVarTuple():
                self._add(node.name, ast.unparse(node))
            case _:
                pass

    def evidence(self, *expressions: ast.AST) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Return ``(binding statements, unbound names)`` for the names an expression reads."""
        names: set[str] = set()
        chains: set[str] = set()
        for expression in expressions:
            for child in ast.walk(expression):
                if isinstance(child, ast.Name):
                    names.add(child.id)
                elif isinstance(child, ast.Attribute):
                    chain = attribute_chain(child)
                    if chain is not None:
                        chains.add(chain)
                    chains.add(f".{child.attr}")
        found: list[str] = []
        unbound: list[str] = []
        for name in sorted(names):
            candidates = self._index.get(name)
            if candidates is None and name not in BUILTIN_NAMES:
                candidates = self._index.get(STAR)
                if candidates is None:
                    unbound.append(name)
            found.extend(candidates or ())
        for chain in sorted(chains):
            found.extend(self._index.get(chain, ()))
        return tuple(dict.fromkeys(found)), tuple(unbound)

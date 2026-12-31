"""Scope-resolved owner evidence for the names and attributes an expression reads.

A test that proves which definition a reviewed statement reads (``test_client_failure_codes.py``)
resolves its names here. A name is resolved the way Python resolves it at the use site: the
innermost function, comprehension or type-parameter scope that binds it, then enclosing function
scopes (class bodies are invisible to nested scopes, except to an annotation scope immediately
within one: a ``type`` alias value, a type-parameter list, or a generic ``def`` or ``class``
header; Python 3.12 language reference, Execution model, "Annotation scopes"), then the module,
then the builtins, with ``global`` and ``nonlocal`` declarations honoured. Only the bindings of the
scope that owns the name become evidence, so a same-named assignment in an unrelated function does
not.

Invariant (fail-closed allowlist): a value is accepted only from a binding proven to execute
exactly once, at module scope, before the read, in a namespace no unseen code can write: one
unconditional statement-level binding never deleted or written from another scope. Otherwise the
resolver refuses it (``Refusal`` names the name, form and line) and never picks a candidate.
Refused: a name no scope defines (form ``unbound``); a name a star import may define or shadow; a
``del`` of the owner's name; a module name bound more than once, or under ``if``/``while``/``for``/
``try``/``match``/``with``, or inside an expression that may run zero or many times (an ``and``/
``or`` operand after the first, a conditional expression's branches, a chained comparison after
its first comparator, a comprehension or generator expression past its first iterable, an
``assert``, which ``-O`` removes); any ``global`` or ``nonlocal`` write to the owner's name; a name
with only an annotation (``x: T``); a module or builtin name in a module that may write its
namespace invisibly (``globals()`` used other than for reading, argument-free ``vars()``/
``locals()`` at module scope, ``exec``/``eval`` unless every namespace argument is a fresh ``{}``
display, any other reference to those builtins (an alias), ``__builtins__``, ``builtins.<name>``,
``from builtins import``, ``.f_globals``/``.f_locals``, and ``__name__`` used as a subscript key or
a call argument other than ``logging.getLogger``: the own-module handle); an ``except ... as`` name
read outside its handler; a ``nonlocal`` with no enclosing binding; and a class-body name read in an
annotation that ``from __future__ import annotations`` defers. A class-body or annotation-scope
fallback to an enclosing scope is checked the same way.

A refusal carries every candidate binding and every cause: the module-level statement holding each
binding, ``del``, write, branch or namespace construct of the name, each star import and the
SHA-256 of every project source it may load. A star import whose source is not a project file is
a hard error (``StarSourceError``). So a refused row's digest moves when any of them moves.

Known limits (not refused): bindings inside function and class bodies (rebinding, branches, lazy
expressions) stay evidence with every candidate; writes from other modules or through an imported
module object; computed ``getattr``/``setattr``; ``.__dict__``; ``sys.modules`` aliased without
``__name__``; a class-body read that runs before its class binding with no outer binding.

Attribute stores (``a.b = ...``, ``self.x = ...``) and class members are not name bindings. They
stay indexed module-wide by chain text and by ``.attr`` so that a changed attribute owner stales
every row that reads that attribute.
"""

from __future__ import annotations

import ast
import builtins
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path, PurePosixPath

# Interpreter-provided names: builtins plus the module globals the import system sets that
# ``builtins`` does not list. None of them is defined by the source under review.
BUILTIN_NAMES = frozenset(dir(builtins)) | {"__file__", "__cached__", "__path__"}
STAR = "*"
# ``(module, level) -> cause texts`` of the project sources a star import may load.
StarSource = Callable[[str | None, int], tuple[str, ...]]


class StarSourceError(ValueError):
    """A star import whose source is not a project file: its names cannot be bound."""


def _star_candidates(importer: str, module: str | None, level: int) -> list[str]:
    """Project-relative paths ``from <module> import *`` in ``importer`` may load.

    A relative import has one base; an absolute one may be found from any directory above the
    importer (the scanned roots put ``src``, a tool folder or the project root on the path), so
    every such base is a candidate and every existing one is bound.
    """
    folders = PurePosixPath(importer).parent.parts
    tail = tuple(module.split(".")) if module else ()
    if level:
        if level - 1 > len(folders):
            return []
        bases = [folders[: len(folders) - (level - 1)]]
    else:
        bases = [folders[:index] for index in range(len(folders), -1, -1)]
    found: list[str] = []
    for base in bases:
        parts = (*base, *tail)
        if tail:  # ``from . import *`` loads the package itself, never a sibling module
            found.append("/".join(parts) + ".py")
        found.append("/".join((*parts, "__init__.py")))
    return found


def project_reader(root: Path) -> Callable[[str], bytes | None]:
    """Bytes of a project file by root-relative path; ``None`` outside the root or when absent."""
    base = root.resolve()

    def read(relative: str) -> bytes | None:
        path = (base / relative).resolve()
        if not path.is_relative_to(base) or not path.is_file():
            return None
        return path.read_bytes()

    return read


def project_star_source(importer: str, read: Callable[[str], bytes | None]) -> StarSource:
    """Resolver binding a star import of ``importer`` to the digests of its project sources.

    ``read`` returns a project file's bytes by relative path, or ``None`` when there is none.
    Star imports inside a source are followed; any star import with no project source raises.
    """

    def resolve(module: str | None, level: int) -> tuple[str, ...]:
        texts: list[str] = []
        seen: set[str] = set()
        pending = [(importer, module, level)]
        while pending:
            source, name, depth = pending.pop()
            hits = []
            for relative in _star_candidates(source, name, depth):
                data = read(relative)
                if data is not None:
                    hits.append((relative, data))
            if not hits:
                raise StarSourceError(
                    f"{source}: star import of {'.' * depth}{name or ''} has no project source"
                )
            for relative, data in hits:
                if relative in seen:
                    continue
                seen.add(relative)
                texts.append(f"star source {relative} sha256 {sha256(data).hexdigest()}")
                for node in ast.walk(ast.parse(data, filename=relative)):
                    if isinstance(node, ast.ImportFrom) and any(
                        alias.name == STAR for alias in node.names
                    ):
                        pending.append((relative, node.module, node.level))
        return tuple(sorted(texts))

    return resolve


# Record kinds: a binding, an ``except ... as`` binding, a ``del`` and a subscript store.
_BIND, _EXCEPT, _DELETE, _MUTATE = range(4)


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


def _deferred_annotation_names(tree: ast.Module) -> frozenset[int]:
    """Ids of the names inside annotations that ``from __future__ import annotations`` defers.

    Such an annotation is never evaluated where it is written; a reader (``get_type_hints``, a
    model library) picks its namespace, so a class-body name read there has no lexical answer.
    """
    future = any(
        isinstance(node, ast.ImportFrom)
        and node.module == "__future__"
        and node.level == 0
        and any(alias.name == "annotations" for alias in node.names)
        for node in tree.body
    )
    found: set[int] = set()
    if not future:
        return frozenset()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            annotations = [item.annotation for item in _parameters(node.args)] + [node.returns]
        elif isinstance(node, ast.AnnAssign):
            annotations = [node.annotation]
        else:
            continue
        for annotation in annotations:
            if annotation is not None:
                found.update(
                    id(item) for item in ast.walk(annotation) if isinstance(item, ast.Name)
                )
    return frozenset(found)


def _read_only_use(call: ast.Call, parents: dict[int, ast.AST]) -> bool:
    """Whether a namespace call's result is only read where it is produced."""
    parent = parents.get(id(call))
    if isinstance(parent, ast.Subscript) and parent.value is call:
        return isinstance(parent.ctx, ast.Load)  # ``+=`` and ``del`` targets are Store/Del
    if isinstance(parent, ast.Compare) and call in parent.comparators:
        return all(isinstance(op, ast.In | ast.NotIn) for op in parent.ops)
    if isinstance(parent, ast.Attribute) and parent.value is call:
        outer = parents.get(id(parent))
        # Read-only ``dict`` methods (protocol-bound); every other use may write the namespace.
        return (
            parent.attr in ("get", "keys", "values", "items")
            and isinstance(outer, ast.Call)
            and outer.func is parent
        )
    return False


@dataclass(eq=False)
class _Scope:
    kind: str  # module | class | function | comprehension | typeparams
    parent: _Scope | None
    globals: set[str] = field(default_factory=set)
    nonlocals: set[str] = field(default_factory=set)
    own: set[str] = field(default_factory=set)  # names bound or deleted by this scope's code
    local: set[str] = field(default_factory=set)  # ``own`` minus global/nonlocal declarations
    star: int = 0  # line of a star import in this scope, 0 when there is none
    bindings: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    deleted: set[str] = field(default_factory=set)
    excepts: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class _Record:
    order: int
    kind: int
    scope: _Scope
    name: str
    text: str
    line: int
    conditional: bool  # written under ``if``/``try``/``match``/loop/``with`` of its own scope
    declaration: bool  # ``x: T`` without a value: makes the name local, binds nothing
    lazy: bool  # inside an expression of its frame that may run zero or many times
    top: int  # index of the module-level statement that holds it (a refusal cause)


def _frame(scope: _Scope) -> _Scope:
    """The function, class or module scope whose code runs a comprehension's expressions."""
    while scope.kind == "comprehension" and scope.parent is not None:
        scope = scope.parent
    return scope


@dataclass(frozen=True)
class Refusal:
    """Why a read has no single proven binding; ``form`` ``unbound`` means nothing binds it."""

    name: str
    form: str
    line: int
    candidates: tuple[str, ...] = ()

    def describe(self) -> str:
        return f"{self.name}: {self.form} (line {self.line})"


def _line(node: ast.AST) -> int:
    """Source line of a node, or of its first descendant that has one (``withitem`` has none)."""
    for item in ast.walk(node):
        line = getattr(item, "lineno", None)
        if isinstance(line, int):
            return line
    return 0


# Statements whose body may run zero or several times: a binding below one is not unconditional.
_BRANCHES = (
    ast.If,
    ast.While,
    ast.For,
    ast.AsyncFor,
    ast.Try,
    ast.TryStar,
    ast.Match,
    ast.With,
    ast.AsyncWith,
)
# The namespace builtins and dict read methods below are written inline, inside functions, so
# that this scanned module gains no module-level string table in the C25 census.


class Bindings:
    """Scope-resolved index of one module and the evidence an expression depends on."""

    def __init__(self, tree: ast.Module, star_source: StarSource | None = None) -> None:
        self._attributes: dict[str, list[str]] = defaultdict(list)
        self._order: dict[int, int] = {}
        for index, node in enumerate(ast.walk(tree)):
            self._order[id(node)] = index
            self._index_attributes(node)
        # Module-level statement of every node: the unit a refusal freezes as its cause.
        self._body = tree.body
        self._tops: dict[int, int] = {}
        for position, statement in enumerate(tree.body):
            for node in ast.walk(statement):
                self._tops[id(node)] = position
        self._top_texts: dict[int, str] = {}
        self._lazy: dict[_Scope, int] = defaultdict(int)
        self._causes: dict[tuple[_Scope, str], set[int]] = defaultdict(set)
        self._star_causes = self._resolve_stars(tree, star_source)
        self.module = _Scope("module", None)
        self._scopes = [self.module]
        self._records: list[_Record] = []
        self._scope_of: dict[int, _Scope] = {}
        self._active: dict[int, frozenset[tuple[_Scope, str]]] = {}
        self._handlers: list[tuple[_Scope, str]] = []
        self._lookups: dict[tuple[_Scope, str, bool], tuple[_Scope | None, int]] = {}
        self._deferred = _deferred_annotation_names(tree)
        self._open: dict[_Scope, int] = defaultdict(int)
        # First reason, per (owning scope, name), that the binding of a name cannot be proven.
        self._unproven: dict[tuple[_Scope, str], tuple[str, int]] = {}
        self._walk(tree, self.module)
        self._finalize()
        writes = self._find_namespace_writes(tree)
        self._namespace_write: tuple[str, int, tuple[str, ...]] | None = None
        if writes:
            self._namespace_write = (
                ", ".join(sorted({form for form, _, _ in writes})),
                writes[0][1],
                self._texts_of({top for _, _, top in writes}),
            )

    def _resolve_stars(self, tree: ast.Module, star_source: StarSource | None) -> tuple[str, ...]:
        """Cause texts of every star import: its statement and the digests of its sources."""
        texts: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and any(a.name == STAR for a in node.names):
                if star_source is None:
                    raise StarSourceError(
                        f"star import at line {node.lineno} with no project source resolver"
                    )
                texts.append(self._text_of(self._tops[id(node)]))
                texts.extend(star_source(node.module, node.level))
        return tuple(dict.fromkeys(texts))

    def _text_of(self, top: int) -> str:
        text = self._top_texts.get(top)
        if text is None:
            text = self._top_texts[top] = ast.unparse(self._body[top])
        return text

    def _texts_of(self, tops: set[int]) -> tuple[str, ...]:
        return tuple(self._text_of(top) for top in sorted(tops))

    # Attribute chains and class members: module-wide, scope-free (see the module docstring).

    def _add_attribute(self, key: str, text: str) -> None:
        self._attributes[key].append(text)

    def _index_attributes(self, node: ast.AST) -> None:
        if isinstance(node, ast.Assign | ast.AnnAssign | ast.AugAssign | ast.NamedExpr):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                for child in ast.walk(target):
                    if isinstance(child, ast.Attribute) and isinstance(child.ctx, ast.Store):
                        chain = attribute_chain(child)
                        if chain is not None:
                            self._add_attribute(chain, ast.unparse(node))
                        self._add_attribute(f".{child.attr}", ast.unparse(node))
        elif isinstance(node, ast.For | ast.AsyncFor):
            self._index_target_attributes(
                node.target, f"for {ast.unparse(node.target)} in {ast.unparse(node.iter)}"
            )
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            self._index_target_attributes(node.optional_vars, f"with {ast.unparse(node)}")
        elif isinstance(node, ast.comprehension):
            self._index_target_attributes(node.target, ast.unparse(node))
        elif isinstance(node, ast.ClassDef):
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
                                self._add_attribute(f".{child.id}", ast.unparse(statement))
                elif isinstance(statement, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                    self._add_attribute(f".{statement.name}", ast.unparse(statement))

    def _index_target_attributes(self, target: ast.AST, text: str) -> None:
        for child in ast.walk(target):
            if isinstance(child, ast.Attribute) and isinstance(child.ctx, ast.Store):
                chain = attribute_chain(child)
                if chain is not None:
                    self._add_attribute(chain, text)
                self._add_attribute(f".{child.attr}", text)

    # Pass 1: scope tree, binding records and the scope of every name node.

    def _new_scope(self, kind: str, parent: _Scope) -> _Scope:
        scope = _Scope(kind, parent)
        self._scopes.append(scope)
        return scope

    def _record(
        self,
        node: ast.AST,
        kind: int,
        scope: _Scope,
        name: str,
        text: str,
        declaration: bool = False,
    ) -> None:
        self._records.append(
            _Record(
                self._order[id(node)],
                kind,
                scope,
                name,
                text,
                _line(node),
                self._open[scope] > 0,
                declaration,
                self._lazy[_frame(scope)] > 0,
                self._tops.get(id(node), -1),
            )
        )

    def _lazily(self, nodes: Sequence[ast.AST | None], scope: _Scope) -> None:
        """Walk expressions that may run zero or many times when their frame runs once."""
        self._lazy[_frame(scope)] += 1
        try:
            self._walk_all(nodes, scope)
        finally:
            self._lazy[_frame(scope)] -= 1

    def _store(
        self,
        node: ast.AST,
        target: ast.AST,
        text: str,
        scope: _Scope,
        declaration: bool = False,
    ) -> None:
        """Record what a binding target binds; a subscript store mutates its root name."""
        if isinstance(target, ast.Name):
            self._record(node, _BIND, scope, target.id, text, declaration)
        elif isinstance(target, ast.Tuple | ast.List):
            for item in target.elts:
                self._store(node, item, text, scope)
        elif isinstance(target, ast.Starred):
            self._store(node, target.value, text, scope)
        elif isinstance(target, ast.Subscript):
            root = target.value
            while isinstance(root, ast.Attribute | ast.Subscript):
                root = root.value
            if isinstance(root, ast.Name):
                self._record(node, _MUTATE, scope, root.id, text)

    def _children(self, node: ast.AST, scope: _Scope) -> None:
        for child in ast.iter_child_nodes(node):
            self._walk(child, scope)

    def _walk_all(self, nodes: Sequence[ast.AST | None], scope: _Scope) -> None:
        for item in nodes:
            if item is not None:
                self._walk(item, scope)

    def _type_params(self, node: ast.AST, scope: _Scope) -> _Scope:
        """Scope that holds a definition's type parameters (the enclosing one when it has none)."""
        params = getattr(node, "type_params", [])
        if not params:
            return scope
        inner = self._new_scope("typeparams", scope)
        for item in params:
            self._record(item, _BIND, inner, item.name, ast.unparse(item))
            self._children(item, inner)
        return inner

    def _walk(self, node: ast.AST, scope: _Scope) -> None:
        if not isinstance(node, _BRANCHES):
            self._visit(node, scope)
            return
        # The test or iterable is also marked: conservative, it only ever adds a refusal.
        self._open[scope] += 1
        try:
            self._visit(node, scope)
        finally:
            self._open[scope] -= 1

    def _visit(self, node: ast.AST, scope: _Scope) -> None:
        match node:
            case ast.Name():
                self._scope_of[id(node)] = scope
                if self._handlers:
                    self._active[id(node)] = frozenset(self._handlers)
                if isinstance(node.ctx, ast.Del):
                    self._record(node, _DELETE, scope, node.id, "")
            case ast.Import() | ast.ImportFrom():
                text = ast.unparse(node)
                for alias in node.names:
                    if alias.name == STAR:
                        scope.star = scope.star or _line(node)
                    else:
                        self._record(
                            node, _BIND, scope, alias.asname or alias.name.split(".")[0], text
                        )
            case ast.Assign() | ast.AnnAssign() | ast.AugAssign() | ast.NamedExpr():
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                target_scope = scope
                if isinstance(node, ast.NamedExpr):
                    while target_scope.kind == "comprehension" and target_scope.parent is not None:
                        target_scope = target_scope.parent
                declaration = isinstance(node, ast.AnnAssign) and node.value is None
                for target in targets:
                    self._store(node, target, ast.unparse(node), target_scope, declaration)
                self._children(node, scope)
            case ast.For() | ast.AsyncFor():
                text = f"for {ast.unparse(node.target)} in {ast.unparse(node.iter)}"
                self._store(node, node.target, text, scope)
                self._children(node, scope)
            case ast.withitem():
                if node.optional_vars is not None:
                    self._store(node, node.optional_vars, f"with {ast.unparse(node)}", scope)
                self._children(node, scope)
            case ast.ListComp() | ast.SetComp() | ast.GeneratorExp() | ast.DictComp():
                self._comprehension(node, scope)
            case ast.Lambda():
                for default in [*node.args.defaults, *node.args.kw_defaults]:
                    if default is not None:
                        self._walk(default, scope)
                inner = self._new_scope("function", scope)
                for item in _parameters(node.args):
                    self._record(node, _BIND, inner, item.arg, ast.unparse(node))
                self._walk(node.body, inner)
            case ast.FunctionDef() | ast.AsyncFunctionDef():
                self._function(node, scope)
            case ast.ClassDef():
                self._record(node, _BIND, scope, node.name, ast.unparse(node))
                header = self._type_params(node, scope)
                self._walk_all(node.decorator_list, scope)
                self._walk_all([*node.bases, *node.keywords], header)
                body = self._new_scope("class", header)
                for statement in node.body:
                    self._walk(statement, body)
            case ast.TypeAlias():
                self._store(node, node.name, ast.unparse(node), scope)
                self._walk(node.name, scope)
                self._walk(node.value, self._lazy_scope(node, scope))
            case ast.Global():
                scope.globals.update(node.names)
            case ast.Nonlocal():
                scope.nonlocals.update(node.names)
            case ast.ExceptHandler():
                if node.type is not None:
                    self._walk(node.type, scope)
                if node.name:
                    kind = ast.unparse(node.type) if node.type is not None else ""
                    self._record(node, _EXCEPT, scope, node.name, f"except {kind} as {node.name}")
                    self._handlers.append((scope, node.name))
                self._walk_all(list(node.body), scope)
                if node.name:
                    self._handlers.pop()
            # Expressions whose later parts may run zero times (or, past a comprehension's first
            # iterable, many times): a walrus there binds conditionally.
            case ast.BoolOp():
                self._walk(node.values[0], scope)
                self._lazily(node.values[1:], scope)
            case ast.IfExp():
                self._walk(node.test, scope)
                self._lazily([node.body, node.orelse], scope)
            case ast.Compare():
                self._walk_all([node.left, node.comparators[0]], scope)
                self._lazily(node.comparators[1:], scope)
            case ast.Assert():
                self._lazily([node.test, node.msg], scope)  # removed under ``python -O``
            case ast.Match():
                for case in node.cases:
                    text = f"match {ast.unparse(node.subject)}: case {ast.unparse(case.pattern)}"
                    for child in ast.walk(case.pattern):
                        if isinstance(child, ast.MatchAs | ast.MatchStar) and child.name:
                            self._record(node, _BIND, scope, child.name, text)
                        elif isinstance(child, ast.MatchMapping) and child.rest:
                            self._record(node, _BIND, scope, child.rest, text)
                self._children(node, scope)
            case _:
                self._children(node, scope)

    def _lazy_scope(self, node: ast.TypeAlias, scope: _Scope) -> _Scope:
        """Scope of a ``type`` statement's value: lazily evaluated, so a class body is skipped."""
        return self._type_params(node, self._new_scope("typeparams", scope))

    def _function(self, node: ast.FunctionDef | ast.AsyncFunctionDef, scope: _Scope) -> None:
        self._record(node, _BIND, scope, node.name, ast.unparse(node))
        header = self._type_params(node, scope)
        self._walk_all(node.decorator_list, scope)
        self._walk_all([*node.args.defaults, *node.args.kw_defaults], scope)
        annotations = [item.annotation for item in _parameters(node.args)] + [node.returns]
        self._walk_all(annotations, header)
        inner = self._new_scope("function", header)
        for item in _parameters(node.args):
            self._record(node, _BIND, inner, item.arg, _header(node))
        for statement in node.body:
            self._walk(statement, inner)

    def _comprehension(
        self,
        node: ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp,
        scope: _Scope,
    ) -> None:
        inner = self._new_scope("comprehension", scope)
        # Only the first iterable is evaluated in the enclosing scope, eagerly; everything after it
        # runs once per item (zero times for an empty iterable, or never for an unconsumed
        # generator expression).
        self._walk(node.generators[0].iter, scope)
        self._lazy[_frame(scope)] += 1
        try:
            for position, generator in enumerate(node.generators):
                if position:
                    self._walk(generator.iter, inner)
                self._store(generator, generator.target, ast.unparse(generator), inner)
                self._walk(generator.target, inner)
                self._walk_all(list(generator.ifs), inner)
            if isinstance(node, ast.DictComp):
                self._walk_all([node.key, node.value], inner)
            else:
                self._walk(node.elt, inner)
        finally:
            self._lazy[_frame(scope)] -= 1

    # Pass 2: ownership of every record, then the evidence lists.

    def _finalize(self) -> None:
        for record in self._records:
            if record.kind != _MUTATE:
                record.scope.own.add(record.name)
        for scope in self._scopes:
            scope.local = scope.own - scope.globals - scope.nonlocals
        for record in self._records:
            if record.kind != _MUTATE and record.name in record.scope.globals:
                self.module.local.add(record.name)  # ``global`` makes the module own the binding
        module_bindings: dict[str, int] = defaultdict(int)
        self._assigned: set[tuple[_Scope, str]] = set()
        for record in sorted(self._records, key=lambda item: item.order):
            owner, _ = self._lookup(record.name, record.scope)
            if owner is None:
                continue
            key = (owner, record.name)
            if record.top >= 0:
                self._causes[key].add(record.top)
            if record.kind != _MUTATE:
                if record.name in record.scope.globals:
                    self._unprove(key, "global write", record.line)
                elif record.name in record.scope.nonlocals:
                    self._unprove(key, "nonlocal write", record.line)
            if record.kind == _DELETE:
                owner.deleted.add(record.name)
                self._unprove(key, "del", record.line)
                continue
            if record.kind == _EXCEPT:
                owner.excepts.add(record.name)
            if record.kind != _MUTATE and not record.declaration:
                self._assigned.add(key)
                if owner is self.module:
                    module_bindings[record.name] += 1
                    if module_bindings[record.name] > 1:
                        self._unprove(key, "rebound", record.line)
                    if record.conditional:
                        self._unprove(key, "conditional binding", record.line)
                    if record.lazy:
                        self._unprove(key, "lazy expression binding", record.line)
            owner.bindings[record.name].append(record.text)

    def _unprove(self, key: tuple[_Scope, str], form: str, line: int) -> None:
        """Add a form; the refusal lists every form, sorted, with the first recorded line."""
        forms, first = self._unproven.get(key, ("", line))
        merged = sorted({*filter(None, forms.split(", ")), form})
        self._unproven[key] = (", ".join(merged), first)

    def _builtin_read(self, node: ast.Name) -> bool:
        """Whether a name read reaches the builtins (no source binding); unknown counts as yes."""
        scope = self._scope_of.get(id(node))
        return scope is None or self._lookup(node.id, scope)[0] is None

    def _plain_import_of(self, node: ast.expr, module: str) -> bool:
        """``node`` is a name whose only binding is ``import <module>`` (or ``as`` it)."""
        if not isinstance(node, ast.Name):
            return False
        scope = self._scope_of.get(id(node))
        owner = None if scope is None else self._lookup(node.id, scope)[0]
        if owner is None or (owner, node.id) in self._unproven:
            return False
        texts = owner.bindings.get(node.id, [])
        allowed = {f"import {module}", f"import {module} as {node.id}"}
        return bool(texts) and all(text in allowed for text in texts)

    def _is_logger_call(self, call: ast.AST | None) -> bool:
        """``logging.getLogger(...)`` with ``logging`` the imported module: reads ``__name__``."""
        return (
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and call.func.attr == "getLogger"
            and self._plain_import_of(call.func.value, "logging")
        )

    def _find_namespace_writes(self, tree: ast.Module) -> list[tuple[str, int, int]]:
        """Every construct that may write module globals the binding records cannot see.

        Returns ``(form, line, module-level statement index)`` in walk order. ``globals()``
        anywhere, and argument-free ``vars()``/``locals()`` at module scope (there they are the
        module namespace), count unless used read-only: subscripted for a load, tested with ``in``
        or asked ``get``/``keys``/``values``/``items``. ``exec``/``eval`` count unless a globals
        argument is given and every namespace argument is a ``{...}`` display (a fresh dict).
        Any other reference to these builtins is an alias that may reach the namespace, as are
        ``__builtins__``, ``builtins.<name>``, ``from builtins import`` of them, the frame
        namespaces ``.f_globals``/``.f_locals`` and ``__name__`` as a subscript key or call
        argument (``sys.modules[__name__]``, ``__import__(__name__)``, ...), except as the
        argument of ``logging.getLogger``.
        """
        parents: dict[int, ast.AST] = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                parents[id(child)] = node
        # Python builtin names (protocol-bound) that execute in or expose a namespace.
        namespace_names = ("globals", "vars", "locals", "exec", "eval")
        found: list[tuple[str, int, int]] = []

        def add(form: str, node: ast.AST) -> None:
            found.append((f"namespace write ({form})", _line(node), self._tops.get(id(node), 0)))

        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                if (
                    node.module == "builtins"
                    and node.level == 0
                    and any(alias.name in (*namespace_names, STAR) for alias in node.names)
                ):
                    add("from builtins import", node)
                continue
            if isinstance(node, ast.Attribute):
                if node.attr in ("f_globals", "f_locals"):
                    add(f".{node.attr}", node)
                elif node.attr in namespace_names and self._plain_import_of(node.value, "builtins"):
                    add(f"builtins.{node.attr}", node)
                continue
            if not (isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)):
                continue
            if not self._builtin_read(node):
                continue  # a source binding of the same name shadows the builtin
            parent = parents.get(id(node))
            name = node.id
            if name == "__builtins__":
                add("__builtins__", node)
            elif name == "__name__":
                if isinstance(parent, ast.Subscript) and parent.slice is node:
                    add("[__name__] key", node)
                elif isinstance(parent, ast.keyword):
                    if not self._is_logger_call(parents.get(id(parent))):
                        add("__name__ argument", node)
                elif (
                    isinstance(parent, ast.Call)
                    and parent.func is not node
                    and not self._is_logger_call(parent)
                ):
                    add("__name__ argument", node)
            elif name in namespace_names:
                if not (isinstance(parent, ast.Call) and parent.func is node):
                    add(f"alias of {name}", node)
                elif name in ("exec", "eval"):
                    given = parent.args[1:3] + [
                        kw.value for kw in parent.keywords if kw.arg in ("globals", "locals")
                    ]
                    has_globals = len(parent.args) > 1 or any(
                        kw.arg == "globals" for kw in parent.keywords
                    )
                    hidden = any(isinstance(arg, ast.Starred) for arg in parent.args) or any(
                        kw.arg is None for kw in parent.keywords
                    )
                    fresh = all(isinstance(item, ast.Dict) for item in given)
                    if hidden or not has_globals or not fresh:
                        add(f"{name} without a fresh dict", node)
                elif parent.args or parent.keywords:
                    continue  # ``vars(obj)`` reads another object's attributes
                elif name != "globals" and self._scope_of.get(id(node)) is not self.module:
                    continue  # a function's own ``vars()``/``locals()``
                elif not _read_only_use(parent, parents):
                    add(f"{name}()", node)
        return found

    def _lookup(
        self, name: str, scope: _Scope, skip_classes: bool = False
    ) -> tuple[_Scope | None, int]:
        """Return ``(owning scope or None, line of a star import on the path or 0)`` for a read.

        A class body is visible to the scope that reads from it and, per the Python 3.12 language
        reference (Execution model, "Annotation scopes"), to an annotation scope immediately within
        it or within another annotation scope that is immediately within it; every other nested
        scope skips it. ``skip_classes`` hides even the start scope's own class, for the fallback
        of a name that a class body has not bound yet.
        """
        cached = self._lookups.get((scope, name, skip_classes))
        if cached is not None:
            return cached
        starred = 0
        nonlocal_only = False
        owner: _Scope | None = None
        current: _Scope | None = scope
        annotation_chain = True  # every scope below ``current`` on the path is an annotation scope
        while current is not None:
            if current.kind == "class" and (
                skip_classes or (current is not scope and not annotation_chain)
            ):
                annotation_chain = False
                current = current.parent
                continue
            starred = starred or current.star
            if name in current.globals:
                owner = None if nonlocal_only else self.module
                starred = starred or self.module.star
                break
            if name in current.nonlocals:
                nonlocal_only = True
            elif name in current.local and not (nonlocal_only and current.kind == "module"):
                owner = current
                break
            annotation_chain = annotation_chain and current.kind == "typeparams"
            current = current.parent
        result = (owner, starred)
        self._lookups[(scope, name, skip_classes)] = result
        return result

    def _unproven_owner(
        self, owner: _Scope | None, name: str, line: int, texts: list[str]
    ) -> Refusal | None:
        """Refusal when the owner's binding of ``name`` is not one unconditional assignment.

        ``owner`` ``None`` is a builtin read: only an invisible module namespace write can
        shadow it.
        """
        if owner is not None:
            texts = texts + [item for item in owner.bindings.get(name, ()) if item not in texts]
            unproven = self._unproven.get((owner, name))
            if unproven is not None:
                return Refusal(
                    name, unproven[0], unproven[1], self._with_causes(texts, owner, name)
                )
            if (owner, name) not in self._assigned:
                return Refusal(name, "no assignment", line, self._with_causes(texts, owner, name))
        if (owner is None or owner is self.module) and self._namespace_write is not None:
            form, write_line, writers = self._namespace_write
            causes = self._with_causes(texts, owner, name, writers)
            return Refusal(name, form, write_line, causes)
        return None

    def _with_causes(
        self,
        texts: list[str],
        owner: _Scope | None,
        name: str,
        extra: Sequence[str] = (),
    ) -> tuple[str, ...]:
        """Candidates plus every cause: the module-level statements of the name's records."""
        causes = self._texts_of(self._causes.get((owner, name), set())) if owner else ()
        return tuple(dict.fromkeys([*texts, *causes, *extra]))

    def _resolve(self, node: ast.Name) -> list[str] | Refusal:
        """Binding statements live for a name read, or the refusal when they cannot be proven."""
        scope = self._scope_of.get(id(node))
        if scope is None:
            raise ValueError(f"name {node.id!r} is not part of the indexed module")
        name, line = node.id, node.lineno
        owner, starred = self._lookup(name, scope)
        if starred:
            texts = list(owner.bindings.get(name, ())) if owner is not None else []
            return Refusal(
                name,
                "star import",
                starred,
                self._with_causes(texts, owner, name, self._star_causes),
            )
        if owner is None:
            if name not in BUILTIN_NAMES:
                return Refusal(name, "unbound", line)
            return self._unproven_owner(None, name, line, []) or []
        texts = list(owner.bindings.get(name, ()))
        refusal = self._unproven_owner(owner, name, line, [])
        if refusal is not None:
            return refusal
        if name in owner.excepts and (scope, name) not in self._active.get(id(node), ()):
            # An ``except ... as`` name is cleared when its handler ends.
            return Refusal(
                name, "except name outside its handler", line, self._with_causes(texts, owner, name)
            )
        if owner.kind != "class":
            return texts
        if id(node) in self._deferred:
            # A string annotation is resolved by its reader, not lexically.
            return Refusal(
                name, "deferred class annotation", line, self._with_causes(texts, owner, name)
            )
        if owner is scope and scope.parent is not None:
            # A class-body name falls back to the enclosing scopes while it is still unbound.
            outer = scope.parent
            while outer.kind == "class" and outer.parent is not None:
                outer = outer.parent
            fallback, outer_star = self._lookup(name, outer, skip_classes=True)
        elif owner is not scope:
            # An annotation scope reads the class namespace, then the module globals (an
            # enclosing function is skipped), so an eager read may still reach the module.
            fallback, outer_star = self._lookup(name, self.module, skip_classes=True)
        else:
            return texts
        if outer_star:
            causes = self._with_causes(texts, fallback, name, self._star_causes)
            return Refusal(name, "star import", outer_star, causes)
        # The fallback must be proven as strictly as a direct read: a ``del``, rebinding or
        # namespace write there refuses the read instead of being dropped from the evidence.
        refusal = self._unproven_owner(fallback, name, line, texts)
        if refusal is not None:
            return refusal
        if fallback is not None:
            if name in fallback.excepts:
                causes = self._with_causes(texts, fallback, name)
                return Refusal(name, "except name outside its handler", line, causes)
            texts.extend(fallback.bindings.get(name, ()))
        return texts

    def proven_module_binding(self, node: ast.Name) -> str | None:
        """The one module-level binding statement a read of ``node`` is proven to take.

        ``None`` when the read is refused, owned by any other scope (a local shadow, a parameter,
        a class body) or reaches the builtins: no value can be taken from it.
        """
        scope = self._scope_of.get(id(node))
        if scope is None:
            return None
        owner, _ = self._lookup(node.id, scope)
        resolved = self._resolve(node)
        if owner is not self.module or isinstance(resolved, Refusal) or len(resolved) != 1:
            return None
        return resolved[0]

    def evidence(self, *expressions: ast.AST) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Return ``(binding statements, unbound names)`` for the names an expression reads."""
        found, unbound, _ = self.explain(*expressions)
        return found, unbound

    def explain(
        self, *expressions: ast.AST
    ) -> tuple[tuple[str, ...], tuple[str, ...], tuple[Refusal, ...]]:
        """``evidence`` plus one ``Refusal`` per refused name (the first refused read of it).

        A refused name adds every candidate binding it has to the evidence, so a refused row
        still changes its digest when any candidate changes.
        """
        names: dict[str, list[ast.Name]] = defaultdict(list)
        chains: set[str] = set()
        for expression in expressions:
            for child in ast.walk(expression):
                if isinstance(child, ast.Name):
                    names[child.id].append(child)
                elif isinstance(child, ast.Attribute):
                    chain = attribute_chain(child)
                    if chain is not None:
                        chains.add(chain)
                    chains.add(f".{child.attr}")
        found: list[str] = []
        unbound: list[str] = []
        refusals: list[Refusal] = []
        for name in sorted(names):
            for node in names[name]:
                texts = self._resolve(node)
                if isinstance(texts, Refusal):
                    unbound.append(name)
                    refusals.append(texts)
                    found.extend(texts.candidates)
                    break
                found.extend(texts)
        for chain in sorted(chains):
            found.extend(self._attributes.get(chain, ()))
        return tuple(dict.fromkeys(found)), tuple(unbound), tuple(refusals)

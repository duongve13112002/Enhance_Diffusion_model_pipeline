"""Static detector support: which validated profile keys does runtime code read?

Decision 337(1), R-255. A profile key is a field of a validated settings model reachable from
a profile root. It has an *effect* only when ``src`` reads it through a receiver whose type is
inferred to be that model, and the read can change behaviour. Name-only matches never count:
``PolicySettings.allow_cloud`` and ``CorrectionPolicy.allow_cloud`` are different keys.

Read classification (``Site.kind``):

* ``runtime``: ordinary read, value used.
* ``evidence``: inside a function whose name marks identity, hashing or serialization.
* ``validator``: inside a pydantic validator or ``__post_init__``; validation is not an effect.
* ``config-internal``: inside ``config.py`` or a method of the owning class; counts only when
  the function is on the reviewed derivation table and its output is called from runtime code.
* ``tool``: inside a module listed as a smoke, probe or qualification tool; it exercises a service
  but is not the service, so its reads never make a key effective.
* ``dead``: the read value is assigned to a local that is never loaded afterwards.
* ``hop``: the value is copied into a contract field or an own attribute; it counts only when
  that destination is itself read at runtime (exactly one hop; deeper chains need a reviewed
  mapping row).

The inference is a deliberately small AST type tracker (annotations, constructors, return
annotations, loops over typed containers). Limits are listed in the findings note: a read that
the tracker cannot type is reported as ``unresolved`` and never counted.
"""

from __future__ import annotations

import ast
import inspect
import re
import types
import typing
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from pydantic import BaseModel

ROOT_PACKAGE = "image_correction"

# Annotation vocabulary. Test-only classification of typing names, not a deployment choice.
_SEQUENCE_NAMES = frozenset(
    {
        "tuple", "list", "set", "frozenset", "Sequence", "Iterable", "Collection",
        "Iterator", "MutableSequence", "AbstractSet", "deque", "Tuple", "List", "Set",
        "FrozenSet", "Deque",
    }
)  # fmt: skip
_MAPPING_NAMES = frozenset(
    {"dict", "Mapping", "MutableMapping", "Dict", "OrderedDict", "defaultdict", "MappingProxyType"}
)
_CONSTRUCTOR_METHODS = frozenset(
    {"model_validate", "model_validate_json", "model_construct", "construct", "from_mapping",
     "from_dict", "from_json", "from_settings", "parse_obj", "parse_raw"}
)  # fmt: skip
_WRAPPER_NAMES = frozenset(
    {"Optional", "Final", "ClassVar", "Annotated", "Required", "NotRequired"}
)
_VALIDATOR_DECORATORS = frozenset(
    {"field_validator", "model_validator", "validator", "root_validator", "field_serializer",
     "model_serializer", "computed_field"}
)  # fmt: skip
# Simple function names that build identity, digest or serialized evidence payloads. Checks
# that read a key to compare or refuse (verify_*, require_*, ...) are behaviour, not evidence.
EVIDENCE_NAME_PATTERN = re.compile(
    r"identity|evidence|digest|sha256|fingerprint|payload|_hash|hashes|serializ",
    re.IGNORECASE,
)
BEHAVIOUR_NAME_PATTERN = re.compile(
    r"^_?(verify|require|validate|load|check|recheck|bootstrap|stage)_|_from_settings$"
)
# Functions that only render or report values (F4): a repr or str, metric labels, the service-info
# endpoint and descriptor lookups. Reading a key there changes what is shown, not what is done.
EVIDENCE_FUNCTION_NAMES = frozenset({"__repr__", "__str__", "_labels", "service_info", "describe"})


# A module named for evidence only records or re-checks what a qualification or served run
# produced; reading a key there proves nothing about the service that reads the key (F1).
EVIDENCE_MODULE_PATTERN = re.compile(r"evidence", re.IGNORECASE)


def is_evidence_module(module: str) -> bool:
    return EVIDENCE_MODULE_PATTERN.search(module.rpartition(".")[2]) is not None


def is_evidence_function(qualname: str) -> bool:
    simple = qualname.rsplit(".", 1)[-1]
    if simple in EVIDENCE_FUNCTION_NAMES:
        return True
    return bool(EVIDENCE_NAME_PATTERN.search(simple)) and not BEHAVIOUR_NAME_PATTERN.search(simple)


class Ty(NamedTuple):
    """Inferred static type: instance classes plus an optional element type.

    ``parts`` keeps the positional element types of a fixed-length ``tuple[A, B]`` (F5), so
    unpacking and constant indexing bind each position to its own type; ``elem`` stays the merged
    element type for iteration.
    """

    inst: frozenset[str] = frozenset()
    elem: Ty | None = None
    is_map: bool = False
    parts: tuple[Ty, ...] | None = None

    def merge(self, other: Ty) -> Ty:
        if other.empty():
            return self
        if self.empty():
            return other
        if self.elem is None or other.elem is None:
            elem = self.elem or other.elem
        else:
            elem = self.elem.merge(other.elem)
        parts = None
        if (
            self.parts is not None
            and other.parts is not None
            and len(self.parts) == len(other.parts)
        ):
            parts = tuple(a.merge(b) for a, b in zip(self.parts, other.parts, strict=True))
        return Ty(self.inst | other.inst, elem, self.is_map or other.is_map, parts)

    def empty(self) -> bool:
        return not self.inst and self.elem is None


NO_TYPE = Ty()


@dataclass(frozen=True, order=True)
class KeyRef:
    """A validated profile key: the class that defines the field, and the field name."""

    owner: str
    field: str

    @property
    def ident(self) -> str:
        return f"{self.owner.removeprefix(ROOT_PACKAGE + '.')}.{self.field}"


@dataclass(frozen=True)
class Site:
    module: str
    file: str
    line: int
    function: str
    owner: str
    attr: str
    kind: str
    hop: tuple[str, str] | None = None


@dataclass
class ClassInfo:
    qname: str
    module: str
    bases: list[str]
    fields: dict[str, ast.expr] = field(default_factory=dict)
    methods: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = field(default_factory=dict)
    properties: set[str] = field(default_factory=set)
    init_params: list[str] = field(default_factory=list)


@dataclass
class ModuleInfo:
    name: str
    path: str
    tree: ast.Module
    is_package: bool
    imports: dict[str, str] = field(default_factory=dict)  # local name -> qualified name
    classes: dict[str, str] = field(default_factory=dict)  # local name -> class qname
    functions: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = field(default_factory=dict)
    aliases: dict[str, ast.expr] = field(default_factory=dict)
    variables: dict[str, ast.expr] = field(default_factory=dict)  # annotated module variables


def _decorator_name(node: ast.expr) -> str:
    target = node.func if isinstance(node, ast.Call) else node
    if isinstance(target, ast.Attribute):
        return target.attr
    return target.id if isinstance(target, ast.Name) else ""


class ProjectIndex:
    """Classes, functions and imports of one source tree, built from text only."""

    def __init__(self, sources: Mapping[str, tuple[str, str, bool]]) -> None:
        """``sources``: module name -> (project-relative path, source text, is_package)."""

        self.modules: dict[str, ModuleInfo] = {}
        self.classes: dict[str, ClassInfo] = {}
        for name, (path, text, is_package) in sources.items():
            tree = ast.parse(text, filename=path)
            info = ModuleInfo(name, path, tree, is_package)
            self.modules[name] = info
        for info in self.modules.values():
            self._collect_imports(info)
        for info in self.modules.values():
            self._collect_definitions(info)
        for cls in self.classes.values():
            cls.bases = [self._resolve_class_name(cls.module, b) or b for b in cls.bases]
        self._mro_cache: dict[str, list[str]] = {}

    @classmethod
    def from_directory(cls, source_dir: Path) -> ProjectIndex:
        package_dir = source_dir / ROOT_PACKAGE
        sources: dict[str, tuple[str, str, bool]] = {}
        for path in sorted(package_dir.rglob("*.py")):
            relative = path.relative_to(source_dir)
            parts = list(relative.with_suffix("").parts)
            is_package = parts[-1] == "__init__"
            if is_package:
                parts.pop()
            sources[".".join(parts)] = (
                relative.as_posix(),
                path.read_text(encoding="utf-8"),
                is_package,
            )
        return cls(sources)

    def _collect_imports(self, info: ModuleInfo) -> None:
        package = info.name if info.is_package else info.name.rpartition(".")[0]
        for node in ast.walk(info.tree):
            if isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    parts = package.split(".") if package else []
                    parts = parts[: len(parts) - (node.level - 1)] if node.level > 1 else parts
                    base = ".".join(parts + ([node.module] if node.module else []))
                for alias in node.names:
                    info.imports[alias.asname or alias.name] = f"{base}.{alias.name}"
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.asname:
                        info.imports[alias.asname] = alias.name
                    else:
                        info.imports[alias.name.split(".")[0]] = alias.name.split(".")[0]

    def _collect_definitions(self, info: ModuleInfo) -> None:
        for node in info.tree.body:
            if isinstance(node, ast.ClassDef):
                self._collect_class(info, node)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                info.functions[node.name] = node
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                if node.annotation is not None and _is_type_alias(node.annotation):
                    if node.value is not None:
                        info.aliases[node.target.id] = node.value
                else:
                    info.variables[node.target.id] = node.annotation
            elif isinstance(node, ast.Assign) and len(node.targets) == 1:
                target = node.targets[0]
                if isinstance(target, ast.Name) and _looks_like_type_expression(node.value):
                    info.aliases[target.id] = node.value
            elif isinstance(node, ast.If):
                for inner in node.body + node.orelse:
                    if isinstance(inner, ast.ClassDef):
                        self._collect_class(info, inner)

    def _collect_class(self, info: ModuleInfo, node: ast.ClassDef) -> None:
        qname = f"{info.name}.{node.name}"
        bases = []
        for base in node.bases:
            text = ast.unparse(base)
            bases.append(text.split("[")[0])
        cls = ClassInfo(qname, info.name, bases)
        info.classes[node.name] = qname
        for stmt in node.body:
            if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                cls.fields[stmt.target.id] = stmt.annotation
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                cls.methods[stmt.name] = stmt
                names = {_decorator_name(d) for d in stmt.decorator_list}
                if names & {"property", "cached_property"}:
                    cls.properties.add(stmt.name)
                if stmt.name == "__init__":
                    cls.init_params = [a.arg for a in stmt.args.args[1:]]
                    self._collect_self_fields(cls, stmt)
        self.classes[qname] = cls

    @staticmethod
    def _collect_self_fields(cls: ClassInfo, init: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        params = {
            a.arg: a.annotation for a in init.args.args + init.args.kwonlyargs if a.annotation
        }
        for node in ast.walk(init):
            if isinstance(node, ast.AnnAssign) and _is_self_attribute(node.target):
                assert isinstance(node.target, ast.Attribute)
                cls.fields.setdefault(node.target.attr, node.annotation)
            elif isinstance(node, ast.Assign) and len(node.targets) == 1:
                target = node.targets[0]
                if (
                    _is_self_attribute(target)
                    and isinstance(node.value, ast.Name)
                    and node.value.id in params
                ):
                    assert isinstance(target, ast.Attribute)
                    cls.fields.setdefault(target.attr, params[node.value.id])

    def _resolve_class_name(self, module: str, dotted: str) -> str | None:
        result = self.resolve_name(module, dotted)
        return result if result in self.classes else None

    def resolve_name(self, module: str, dotted: str, depth: int = 0) -> str | None:
        """Qualified project name for a dotted reference seen in ``module``, if any."""

        if depth > 8 or module not in self.modules:
            return None
        info = self.modules[module]
        head, _, rest = dotted.partition(".")
        if head in info.classes and not rest:
            return info.classes[head]
        if head in info.functions and not rest:
            return f"{module}.{head}"
        target = info.imports.get(head)
        if target is None:
            return None
        qualified = f"{target}.{rest}" if rest else target
        owner, _, leaf = qualified.rpartition(".")
        if qualified in self.classes:
            return qualified
        if owner in self.modules:
            if leaf in self.modules[owner].classes:
                return self.modules[owner].classes[leaf]
            if leaf in self.modules[owner].functions:
                return qualified
            if leaf in self.modules[owner].imports or leaf in self.modules[owner].aliases:
                chased = self.resolve_name(owner, leaf, depth + 1)
                return chased or (qualified if leaf in self.modules[owner].aliases else None)
        if qualified in self.modules:
            return qualified
        return None

    def mro(self, qname: str) -> list[str]:
        cached = self._mro_cache.get(qname) if hasattr(self, "_mro_cache") else None
        if cached is not None:
            return cached
        order = [qname]
        for base in self.classes[qname].bases if qname in self.classes else []:
            if base in self.classes:
                for item in self.mro(base):
                    if item not in order:
                        order.append(item)
        if hasattr(self, "_mro_cache"):
            self._mro_cache[qname] = order
        return order

    def defining_class(self, qname: str, attr: str) -> str | None:
        for item in self.mro(qname):
            info = self.classes[item]
            if attr in info.fields or attr in info.properties or attr in info.methods:
                return item
        return None

    def annotation_type(self, module: str, node: ast.expr | None, depth: int = 0) -> Ty:
        """Convert an annotation expression to a ``Ty`` in the scope of ``module``."""

        if node is None or depth > 6:
            return NO_TYPE
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            try:
                return self.annotation_type(
                    module, ast.parse(node.value, mode="eval").body, depth + 1
                )
            except SyntaxError:
                return NO_TYPE
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            return self.annotation_type(module, node.left, depth + 1).merge(
                self.annotation_type(module, node.right, depth + 1)
            )
        if isinstance(node, (ast.Name, ast.Attribute)):
            dotted = ast.unparse(node)
            resolved = self.resolve_name(module, dotted)
            if resolved in self.classes:
                return Ty(frozenset({resolved}))
            alias_module, _, alias_name = (resolved or "").rpartition(".")
            alias = (
                self.modules[alias_module].aliases.get(alias_name)
                if alias_module in self.modules
                else None
            )
            if alias is not None:
                return self.annotation_type(alias_module, alias, depth + 1)
            local = self.modules[module].aliases.get(dotted) if module in self.modules else None
            return self.annotation_type(module, local, depth + 1) if local is not None else NO_TYPE
        if isinstance(node, ast.Subscript):
            head = ast.unparse(node.value).split(".")[-1]
            arguments = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
            if head in _WRAPPER_NAMES or head == "Union":
                result = NO_TYPE
                for argument in arguments[:1] if head == "Annotated" else arguments:
                    result = result.merge(self.annotation_type(module, argument, depth + 1))
                return result
            if head in _SEQUENCE_NAMES:
                items = [
                    a
                    for a in arguments
                    if not (isinstance(a, ast.Constant) and a.value is Ellipsis)
                ]
                types = [self.annotation_type(module, argument, depth + 1) for argument in items]
                inner = NO_TYPE
                for item in types:
                    inner = inner.merge(item)
                # tuple[A, B] (no Ellipsis) has a type per position; tuple[A, ...] does not.
                positional = head in {"tuple", "Tuple"} and len(items) == len(arguments) > 1
                parts = tuple(types) if positional else None
                return Ty(frozenset(), inner, False, parts) if not inner.empty() else NO_TYPE
            if head in _MAPPING_NAMES:
                inner = self.annotation_type(module, arguments[-1], depth + 1)
                return Ty(frozenset(), inner, True) if not inner.empty() else NO_TYPE
            return NO_TYPE
        return NO_TYPE


def _is_self_attribute(node: ast.expr) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "self"
    )


def _is_type_alias(node: ast.expr) -> bool:
    return ast.unparse(node).split(".")[-1] == "TypeAlias"


def _looks_like_type_expression(node: ast.expr) -> bool:
    """Module-level ``X = A | B`` or ``X = Union[A, B]`` style aliases."""

    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return True
    return isinstance(node, ast.Subscript) and ast.unparse(node.value).split(".")[-1] in {
        "Union", "Optional", "Annotated",
    }  # fmt: skip


@dataclass
class Scope:
    module: str
    qualname: str
    owner_class: str | None
    env: dict[str, Ty]
    decorators: set[str]
    is_validator: bool


@dataclass
class ScanResult:
    sites: list[Site] = field(default_factory=list)
    unresolved: list[tuple[str, int, str, str]] = field(
        default_factory=list
    )  # file, line, expr, function
    bulk: list[tuple[str, int, str]] = field(default_factory=list)  # file, line, expression
    callers: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))  # id -> files
    # id -> calling function ids, for calls from ``config.py`` or sibling methods.
    internal_callers: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))

    def by_target(self) -> dict[tuple[str, str], list[Site]]:
        grouped: dict[tuple[str, str], list[Site]] = defaultdict(list)
        for site in self.sites:
            grouped[(site.owner, site.attr)].append(site)
        return grouped


class Scanner:
    """One pass over every function body, typing receivers and classifying reads."""

    def __init__(
        self,
        index: ProjectIndex,
        watched: Iterable[KeyRef],
        parameter_hints: Mapping[str, str] | None = None,
        tool_modules: Collection[str] = (),
    ) -> None:
        """``parameter_hints``: parameter name -> class for ``object``/``Any`` parameters;
        ``tool_modules``: modules whose reads never count (smoke scripts)."""

        self.index = index
        self.tool_modules = frozenset(tool_modules)
        self.parameter_hints = dict(parameter_hints or {})
        self.watched_names = {key.field for key in watched}
        self.watched_owners = {key.owner for key in watched}
        self.known_attributes = {
            name
            for info in index.classes.values()
            for name in (*info.fields, *info.properties, *info.methods)
        }
        self.result = ScanResult()
        self.inferred_fields: dict[tuple[str, str], Ty] = {}
        self.callsite_types: dict[tuple[str, str], Ty] = {}

    def scan(self) -> ScanResult:
        for _ in range(2):
            for module in self.index.modules.values():
                self._infer_fields(module)
        for module in self.index.modules.values():
            self._scan_module(module)
        return self.result

    def _infer_fields(self, module: ModuleInfo) -> None:
        """Type ``self.x = <expr>`` assignments so that attributes without annotations resolve."""

        for node in module.tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                scope = self._function_scope(module, node, None, node.name, {})
                for stmt in ast.walk(node):
                    if isinstance(stmt, ast.Call):
                        self._record_callsite(stmt, scope)
                continue
            if not isinstance(node, ast.ClassDef) or node.name not in module.classes:
                continue
            qname = module.classes[node.name]
            for method in node.body:
                if not isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                scope = self._function_scope(
                    module, method, qname, f"{node.name}.{method.name}", {}
                )
                for stmt in ast.walk(method):
                    if isinstance(stmt, ast.Call):
                        self._record_callsite(stmt, scope)
                for stmt in _walk_own(method):
                    if isinstance(stmt, ast.Assign):
                        targets, value = stmt.targets, stmt.value
                    elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
                        targets, value = [stmt.target], stmt.value
                    else:
                        continue
                    for target in targets:
                        for single, part in _unpack(target, value):
                            if _is_self_attribute(single):
                                assert isinstance(single, ast.Attribute)
                                inferred = self.expr_type(part, scope)
                                if not inferred.empty():
                                    key = (qname, single.attr)
                                    self.inferred_fields[key] = self.inferred_fields.get(
                                        key, NO_TYPE
                                    ).merge(inferred)

    def _scan_module(self, module: ModuleInfo) -> None:
        for node in module.tree.body:
            self._scan_toplevel(module, node, None, "")

    def _scan_toplevel(
        self, module: ModuleInfo, node: ast.stmt, owner: str | None, prefix: str
    ) -> None:
        if isinstance(node, ast.ClassDef):
            qname = module.classes.get(node.name)
            for inner in node.body:
                self._scan_toplevel(module, inner, qname or owner, f"{prefix}{node.name}.")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self._scan_function(module, node, owner, prefix + node.name, {})
        elif isinstance(node, ast.If):
            for inner in node.body + node.orelse:
                self._scan_toplevel(module, inner, owner, prefix)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.Expr)):
            scope = Scope(module.name, f"{prefix}<module>", owner, {}, set(), False)
            self._visit(node, scope)

    def _scan_function(
        self,
        module: ModuleInfo,
        node: ast.FunctionDef | ast.AsyncFunctionDef,
        owner: str | None,
        qualname: str,
        outer_env: dict[str, Ty],
    ) -> None:
        scope = self._function_scope(module, node, owner, qualname, outer_env)
        for statement in node.body:
            statement._parent = node  # type: ignore[attr-defined]
            self._visit(statement, scope)

    def _callee(
        self, call: ast.Call, scope: Scope
    ) -> tuple[str, ast.FunctionDef | ast.AsyncFunctionDef, str] | None:
        """Resolve a call to ``(function id, definition, defining module)`` when plain."""

        func = call.func
        if isinstance(func, (ast.Name, ast.Attribute)) and _plain_dotted(func):
            resolved = self.index.resolve_name(scope.module, ast.unparse(func))
            if resolved in self.index.classes:
                init = self.index.classes[resolved].methods.get("__init__")
                if init is not None:
                    return f"{resolved}.__init__", init, self.index.classes[resolved].module
            elif resolved is not None:
                owner, _, leaf = resolved.rpartition(".")
                module = self.index.modules.get(owner)
                if module is not None and leaf in module.functions:
                    return resolved, module.functions[leaf], owner
        if isinstance(func, ast.Attribute):
            receiver = self.expr_type(func.value, scope)
            for qname in receiver.inst:
                owner_class = self.index.defining_class(qname, func.attr)
                if owner_class is not None and func.attr in self.index.classes[owner_class].methods:
                    info = self.index.classes[owner_class]
                    return f"{owner_class}.{func.attr}", info.methods[func.attr], info.module
        return None

    def _record_callsite(self, call: ast.Call, scope: Scope) -> None:
        constructed = self._constructed_class(call, scope)
        if constructed is not None:
            info = self.index.classes[constructed]
            for keyword in call.keywords:
                if (
                    keyword.arg in self._all_fields(constructed)
                    and self.index.annotation_type(
                        info.module,
                        self.index.classes[
                            self.index.defining_class(constructed, keyword.arg) or constructed
                        ].fields.get(keyword.arg),
                    ).empty()
                ):
                    inferred = self.expr_type(keyword.value, scope)
                    if not inferred.empty():
                        key = (
                            self.index.defining_class(constructed, keyword.arg) or constructed,
                            keyword.arg,
                        )
                        self.inferred_fields[key] = self.inferred_fields.get(key, NO_TYPE).merge(
                            inferred
                        )
        callee = self._callee(call, scope)
        if callee is None:
            return
        function_id, definition, module = callee
        parameters = definition.args.posonlyargs + definition.args.args
        if parameters and parameters[0].arg in {"self", "cls"}:
            parameters = parameters[1:]
        pairs: list[tuple[ast.arg, ast.expr]] = list(zip(parameters, call.args, strict=False))
        by_name = {a.arg: a for a in parameters + definition.args.kwonlyargs}
        for keyword in call.keywords:
            if keyword.arg in by_name:
                pairs.append((by_name[keyword.arg], keyword.value))
        for parameter, value in pairs:
            if self.index.annotation_type(module, parameter.annotation).empty():
                inferred = self.expr_type(value, scope)
                if not inferred.empty():
                    key = (function_id, parameter.arg)
                    self.callsite_types[key] = self.callsite_types.get(key, NO_TYPE).merge(inferred)

    def _inferred_parameter(
        self,
        module: str,
        node: ast.FunctionDef | ast.AsyncFunctionDef,
        owner: str | None,
        name: str,
    ) -> Ty:
        """Type of an unannotated, ``object`` or ``Any`` parameter: call sites, then hints."""

        function_id = f"{owner}.{node.name}" if owner else f"{module}.{node.name}"
        result = self.callsite_types.get((function_id, name), NO_TYPE)
        if result.empty() and name in self.parameter_hints:
            result = Ty(frozenset({self.parameter_hints[name]}))
        return result

    def _function_scope(
        self,
        module: ModuleInfo,
        node: ast.FunctionDef | ast.AsyncFunctionDef,
        owner: str | None,
        qualname: str,
        outer_env: dict[str, Ty],
    ) -> Scope:
        decorators = {_decorator_name(d) for d in node.decorator_list}
        env = dict(outer_env)
        args = node.args
        positional = args.posonlyargs + args.args
        for position, arg in enumerate(positional + args.kwonlyargs):
            if arg.annotation is not None:
                env[arg.arg] = self.index.annotation_type(module.name, arg.annotation)
                if env[arg.arg].empty():
                    env[arg.arg] = self._inferred_parameter(module.name, node, owner, arg.arg)
            elif position == 0 and owner is not None and "staticmethod" not in decorators:
                env[arg.arg] = Ty(frozenset({owner}))
            else:
                env[arg.arg] = self._inferred_parameter(module.name, node, owner, arg.arg)
        for extra in (args.vararg, args.kwarg):
            if extra is not None and extra.annotation is not None:
                env[extra.arg] = self.index.annotation_type(module.name, extra.annotation)
        scope = Scope(
            module.name,
            qualname,
            owner,
            env,
            decorators,
            bool(decorators & _VALIDATOR_DECORATORS) or node.name == "__post_init__",
        )
        self._bind_locals(node, scope)
        return scope

    def _bind_locals(self, function: ast.AST, scope: Scope) -> None:
        for _ in range(2):
            for node in _walk_own(function):
                if isinstance(node, ast.Assign):
                    for target in node.targets:
                        if (
                            isinstance(target, (ast.Tuple, ast.List))
                            and isinstance(node.value, (ast.Tuple, ast.List))
                            and len(target.elts) == len(node.value.elts)
                        ):
                            for single, part in zip(target.elts, node.value.elts, strict=True):
                                self._bind(single, self.expr_type(part, scope), scope)
                        else:
                            self._bind(target, self.expr_type(node.value, scope), scope)
                elif isinstance(node, ast.AnnAssign):
                    declared = self.index.annotation_type(scope.module, node.annotation)
                    if declared.empty() and node.value is not None:
                        declared = self.expr_type(node.value, scope)
                    self._bind(node.target, declared, scope)
                elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
                    self._bind_iteration(node.target, node.iter, scope)
                elif isinstance(node, (ast.With, ast.AsyncWith)):
                    for item in node.items:
                        if item.optional_vars is not None:
                            self._bind(
                                item.optional_vars, self.expr_type(item.context_expr, scope), scope
                            )
                elif isinstance(node, ast.NamedExpr):
                    self._bind(node.target, self.expr_type(node.value, scope), scope)
                elif isinstance(node, ast.Call):
                    self._bind_isinstance(node, scope)

    def _bind_isinstance(self, call: ast.Call, scope: Scope) -> None:
        """``isinstance(name, Cls)`` narrows ``name`` (flow-insensitive union)."""

        if not (
            isinstance(call.func, ast.Name)
            and call.func.id == "isinstance"
            and len(call.args) == 2
            and isinstance(call.args[0], ast.Name)
        ):
            return
        candidates = call.args[1].elts if isinstance(call.args[1], ast.Tuple) else [call.args[1]]
        for candidate in candidates:
            if _plain_dotted(candidate):
                resolved = self.index.resolve_name(scope.module, ast.unparse(candidate))
                if resolved in self.index.classes:
                    self._bind(call.args[0], Ty(frozenset({resolved})), scope)

    def _bind(self, target: ast.expr, value: Ty, scope: Scope) -> None:
        if isinstance(target, (ast.Tuple, ast.List)):
            if value.is_map:
                return
            if (
                value.parts is not None
                and len(value.parts) == len(target.elts)
                and not any(isinstance(element, ast.Starred) for element in target.elts)
            ):
                for element, part in zip(target.elts, value.parts, strict=True):
                    self._bind(element, part, scope)
                return
            if value.elem is not None:
                for element in target.elts:
                    self._bind(element, value.elem, scope)
            return
        if isinstance(target, ast.Name) and not value.empty():
            previous = scope.env.get(target.id)
            scope.env[target.id] = value if previous is None else previous.merge(value)

    def _bind_iteration(self, target: ast.expr, iterable: ast.expr, scope: Scope) -> None:
        if (
            isinstance(iterable, ast.Call)
            and isinstance(iterable.func, ast.Attribute)
            and iterable.func.attr == "items"
            and isinstance(target, ast.Tuple)
            and len(target.elts) == 2
        ):
            container = self.expr_type(iterable.func.value, scope)
            if container.is_map and container.elem is not None:
                self._bind(target.elts[1], container.elem, scope)
            return
        if (
            isinstance(iterable, ast.Call)
            and isinstance(iterable.func, ast.Name)
            and iterable.func.id == "enumerate"
            and iterable.args
            and isinstance(target, ast.Tuple)
            and len(target.elts) == 2
        ):
            self._bind_iteration(target.elts[1], iterable.args[0], scope)
            return
        container = self.expr_type(iterable, scope)
        if container.elem is not None:
            self._bind(target, container.elem, scope)

    def expr_type(self, node: ast.expr | None, scope: Scope) -> Ty:
        if node is None:
            return NO_TYPE
        if isinstance(node, ast.Name):
            if node.id in scope.env:
                return scope.env[node.id]
            variable = self.index.modules[scope.module].variables.get(node.id)
            return self.index.annotation_type(scope.module, variable) if variable else NO_TYPE
        if isinstance(node, ast.Attribute):
            return self._attribute_type(node, scope)
        if isinstance(node, ast.Call):
            return self._call_type(node, scope)
        if isinstance(node, ast.Subscript):
            container = self.expr_type(node.value, scope)
            position = _int_index(node.slice)
            if (
                container.parts is not None
                and position is not None
                and -len(container.parts) <= position < len(container.parts)
            ):
                return container.parts[position]
            return container.elem if container.elem is not None else NO_TYPE
        if isinstance(node, ast.IfExp):
            return self.expr_type(node.body, scope).merge(self.expr_type(node.orelse, scope))
        if isinstance(node, ast.BoolOp):
            result = NO_TYPE
            for value in node.values:
                result = result.merge(self.expr_type(value, scope))
            return result
        if isinstance(node, ast.Await):
            return self.expr_type(node.value, scope)
        return NO_TYPE

    def _attribute_type(self, node: ast.Attribute, scope: Scope) -> Ty:
        receiver = self.expr_type(node.value, scope)
        result = NO_TYPE
        for qname in receiver.inst:
            owner = self.index.defining_class(qname, node.attr)
            if owner is None:
                owner = next(
                    (c for c in self.index.mro(qname) if (c, node.attr) in self.inferred_fields),
                    None,
                )
                if owner is None:
                    continue
            info = self.index.classes[owner]
            if node.attr in info.fields:
                result = result.merge(
                    self.index.annotation_type(info.module, info.fields[node.attr])
                )
            if (qname, node.attr) in self.inferred_fields:
                result = result.merge(self.inferred_fields[(qname, node.attr)])
            if owner != qname and (owner, node.attr) in self.inferred_fields:
                result = result.merge(self.inferred_fields[(owner, node.attr)])
            elif node.attr in info.properties:
                result = result.merge(
                    self.index.annotation_type(info.module, info.methods[node.attr].returns)
                )
        return result

    def _call_type(self, node: ast.Call, scope: Scope) -> Ty:
        func = node.func
        if (
            isinstance(func, ast.Name)
            and func.id == "getattr"
            and len(node.args) >= 2
            and isinstance(node.args[1], ast.Constant)
            and isinstance(node.args[1].value, str)
        ):
            return self._attribute_type(
                ast.Attribute(node.args[0], node.args[1].value, ast.Load()), scope
            )
        wrapper = self._callee(node, scope)
        if (
            wrapper is not None
            and self._is_getattr_wrapper(wrapper[1])
            and len(node.args) >= 2
            and isinstance(node.args[1], ast.Constant)
            and isinstance(node.args[1].value, str)
        ):
            return self._attribute_type(
                ast.Attribute(node.args[0], node.args[1].value, ast.Load()), scope
            )
        if isinstance(func, ast.Name) and func.id in {
            "list",
            "tuple",
            "sorted",
            "set",
            "frozenset",
            "reversed",
        }:
            copied = self.expr_type(node.args[0], scope) if node.args else NO_TYPE
            if func.id in {"list", "tuple"}:
                return copied
            # Reordering or deduplicating loses the positions.
            return Ty(copied.inst, copied.elem, copied.is_map)
        if isinstance(func, (ast.Name, ast.Attribute)):
            dotted = ast.unparse(func)
            resolved = (
                self.index.resolve_name(scope.module, dotted) if _plain_dotted(func) else None
            )
            if resolved in self.index.classes:
                return Ty(frozenset({resolved}))
            if resolved is not None:
                owner, _, leaf = resolved.rpartition(".")
                function = self.index.modules.get(owner, None)
                if function is not None and leaf in function.functions:
                    return self.index.annotation_type(owner, function.functions[leaf].returns)
        if isinstance(func, ast.Attribute):
            if func.attr in _CONSTRUCTOR_METHODS and _plain_dotted(func.value):
                named = self.index.resolve_name(scope.module, ast.unparse(func.value))
                if named in self.index.classes:
                    return Ty(frozenset({named}))
            receiver = self.expr_type(func.value, scope)
            if func.attr in {"model_copy", "copy"}:
                return Ty(receiver.inst)
            if func.attr == "values" and receiver.is_map and receiver.elem is not None:
                return Ty(frozenset(), receiver.elem)
            if func.attr in {"get", "pop"} and receiver.is_map and receiver.elem is not None:
                return receiver.elem
            result = NO_TYPE
            for qname in receiver.inst:
                defining = self.index.defining_class(qname, func.attr)
                if defining is not None and func.attr in self.index.classes[defining].methods:
                    method = self.index.classes[defining].methods[func.attr]
                    result = result.merge(
                        self.index.annotation_type(
                            self.index.classes[defining].module, method.returns
                        )
                    )
            return result
        return NO_TYPE

    def _visit(self, node: ast.AST, scope: Scope) -> None:
        for child in ast.iter_child_nodes(node):
            child._parent = node  # type: ignore[attr-defined]
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            module = self.index.modules[scope.module]
            self._scan_function(
                module, node, scope.owner_class, f"{scope.qualname}.{node.name}", scope.env
            )
            return
        if isinstance(node, ast.ClassDef):
            return
        if isinstance(node, ast.Lambda):
            inner = Scope(
                scope.module,
                scope.qualname,
                scope.owner_class,
                dict(scope.env),
                scope.decorators,
                scope.is_validator,
            )
            for arg in node.args.args:
                inner.env.pop(arg.arg, None)
            self._visit(node.body, inner)
            return
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
            self._record_attribute(node, node.value, node.attr, scope)
        elif isinstance(node, ast.Call):
            self._record_call(node, scope)
        for child in ast.iter_child_nodes(node):
            self._visit(child, scope)

    def _record_call(self, node: ast.Call, scope: Scope) -> None:
        func = node.func
        callee = self._callee(node, scope)
        # A call from a non-runtime module never runs a derivation in production.
        counted = None if scope.module in self.tool_modules else callee
        if (
            counted is not None
            and not scope.is_validator
            and not self._is_runtime_caller(counted[0], scope)
        ):
            self.result.internal_callers[counted[0]].add(f"{scope.module}.{scope.qualname}")
        if counted is not None and self._is_runtime_caller(counted[0], scope):
            path = self.index.modules[scope.module].path
            self.result.callers[counted[0]].add(path)
            owner, _, method = counted[0].rpartition(".")
            for qname, info in self.index.classes.items():
                # Dynamic dispatch: a call through a base class can run any override.
                if method in info.methods and owner in self.index.mro(qname)[1:]:
                    self.result.callers[f"{qname}.{method}"].add(path)
        if (
            isinstance(func, ast.Name)
            and func.id == "getattr"
            and len(node.args) >= 2
            and isinstance(node.args[1], ast.Constant)
            and isinstance(node.args[1].value, str)
        ):
            self._record_attribute(node, node.args[0], node.args[1].value, scope)
        if callee is not None and self._is_getattr_wrapper(callee[1]) and len(node.args) >= 2:
            name = node.args[1]
            if isinstance(name, ast.Constant) and isinstance(name.value, str):
                self._record_attribute(node, node.args[0], name.value, scope)
        if (
            isinstance(func, ast.Attribute)
            and func.attr in {"model_dump", "model_dump_json", "dict"}
            and not self.expr_type(func.value, scope).empty()
        ):
            self.result.bulk.append(
                (self.index.modules[scope.module].path, node.lineno, ast.unparse(node)[:80])
            )
        self._record_bulk_copy(node, scope)

    def _is_runtime_caller(self, function_id: str, scope: Scope) -> bool:
        """A call that can run a derivation at runtime: not a validator, not ``config.py``, and not
        a sibling method of the callee's own class."""

        if scope.is_validator or scope.module == f"{ROOT_PACKAGE}.config":
            return False
        owner = function_id.rpartition(".")[0]
        return scope.owner_class is None or owner not in self.index.mro(scope.owner_class)

    @staticmethod
    def _is_getattr_wrapper(definition: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
        """True for ``def f(obj, name): ... getattr(obj, name)``; a literal ``name`` is a read."""

        names = [a.arg for a in definition.args.posonlyargs + definition.args.args]
        if len(names) < 2:
            return False
        for node in ast.walk(definition):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "getattr"
                and len(node.args) >= 2
                and isinstance(node.args[0], ast.Name)
                and isinstance(node.args[1], ast.Name)
                and (node.args[0].id, node.args[1].id) == (names[0], names[1])
            ):
                return True
        return False

    def _constructed_class(self, call: ast.Call, scope: Scope) -> str | None:
        func = call.func
        if isinstance(func, ast.Attribute) and func.attr in _CONSTRUCTOR_METHODS:
            func = func.value
        if isinstance(func, (ast.Name, ast.Attribute)) and _plain_dotted(func):
            resolved = self.index.resolve_name(scope.module, ast.unparse(func))
            if resolved in self.index.classes:
                return resolved
        return None

    def _record_bulk_copy(self, call: ast.Call, scope: Scope) -> None:
        """``Dest(**src.model_dump())`` or ``Dest.model_validate(src.model_dump())``.

        Every field of ``src`` that ``Dest`` also declares is copied: one hop per shared name.
        """

        destination = self._constructed_class(call, scope)
        if destination is None:
            return
        dumps = [*call.args, *(k.value for k in call.keywords if k.arg is None)]
        for argument in dumps:
            if not (
                isinstance(argument, ast.Call)
                and isinstance(argument.func, ast.Attribute)
                and argument.func.attr in {"model_dump", "dict"}
            ):
                continue
            source = self.expr_type(argument.func.value, scope)
            path = self.index.modules[scope.module].path
            for qname in source.inst:
                for name in self._all_fields(qname):
                    if name not in self._all_fields(destination):
                        continue
                    owner = self.index.defining_class(qname, name)
                    target = self.index.defining_class(destination, name)
                    if owner is None or target is None:
                        continue
                    kind, hop = self._classify(call, owner, name, scope)
                    if kind == "runtime":
                        kind, hop = "hop", (target, name)
                    self.result.sites.append(
                        Site(
                            scope.module, path, call.lineno, scope.qualname, owner, name, kind, hop
                        )
                    )

    def _all_fields(self, qname: str) -> set[str]:
        return {
            f
            for c in self.index.mro(qname)
            if c in self.index.classes
            for f in self.index.classes[c].fields
        }

    def _record_attribute(
        self, node: ast.expr, receiver: ast.expr, attr: str, scope: Scope
    ) -> None:
        if attr not in self.known_attributes:
            return
        typed = self.expr_type(receiver, scope)
        path = self.index.modules[scope.module].path
        if typed.empty():
            if attr in self.watched_names:
                self.result.unresolved.append(
                    (path, node.lineno, f"{ast.unparse(receiver)[:50]}.{attr}", scope.qualname)
                )
            return
        owners: set[str] = set()
        for qname in typed.inst:
            owner = self.index.defining_class(qname, attr)
            if owner is not None:
                owners.add(owner)
        for owner in sorted(owners):
            kind, hop = self._classify(node, owner, attr, scope)
            self.result.sites.append(
                Site(scope.module, path, node.lineno, scope.qualname, owner, attr, kind, hop)
            )

    def _classify(
        self, node: ast.AST, owner: str, attr: str, scope: Scope
    ) -> tuple[str, tuple[str, str] | None]:
        if scope.is_validator:
            return "validator", None
        if scope.module in self.tool_modules:
            return "tool", None
        own_method = (
            owner in self.watched_owners
            and scope.owner_class is not None
            and owner in self.index.mro(scope.owner_class)
        )
        if scope.module == f"{ROOT_PACKAGE}.config" or own_method:
            return "config-internal", None
        if is_evidence_module(scope.module) or is_evidence_function(scope.qualname):
            return "evidence", None
        hop, dead = self._flow(node, scope)
        if dead:
            return "dead", None
        if hop is not None:
            return "hop", hop
        return "runtime", None

    def _flow(self, node: ast.AST, scope: Scope) -> tuple[tuple[str, str] | None, bool]:
        parent = getattr(node, "_parent", None)
        if isinstance(parent, ast.keyword) and parent.arg is not None:
            call = getattr(parent, "_parent", None)
            if isinstance(call, ast.Call) and isinstance(call.func, (ast.Name, ast.Attribute)):
                dotted = ast.unparse(call.func)
                resolved = (
                    self.index.resolve_name(scope.module, dotted)
                    if _plain_dotted(call.func)
                    else None
                )
                if (
                    resolved in self.index.classes
                    and parent.arg in self.index.classes[resolved].fields
                ):
                    destination = self.index.defining_class(resolved, parent.arg)
                    if destination is not None:
                        return (destination, parent.arg), False
        if isinstance(parent, ast.Assign) and parent.value is node and len(parent.targets) == 1:
            target = parent.targets[0]
            if _is_self_attribute(target) and scope.owner_class is not None:
                assert isinstance(target, ast.Attribute)
                destination = self.index.defining_class(scope.owner_class, target.attr)
                return ((destination or scope.owner_class), target.attr), False
            if isinstance(target, ast.Name) and not self._name_is_used(target.id, parent, scope):
                return None, True
        if isinstance(parent, ast.Expr):
            return None, True
        return None, False

    def _name_is_used(self, name: str, assignment: ast.AST, scope: Scope) -> bool:
        function: ast.AST | None = assignment
        while function is not None and not isinstance(
            function, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module)
        ):
            function = getattr(function, "_parent", None)
        if function is None:
            return True
        for node in ast.walk(function):
            if isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Load):
                return True
        return False


def _unpack(target: ast.expr, value: ast.expr) -> list[tuple[ast.expr, ast.expr]]:
    """Pair tuple targets with tuple values; any other shape stays one pair."""

    if (
        isinstance(target, (ast.Tuple, ast.List))
        and isinstance(value, (ast.Tuple, ast.List))
        and len(target.elts) == len(value.elts)
    ):
        return list(zip(target.elts, value.elts, strict=True))
    return [(target, value)]


def _plain_dotted(node: ast.expr) -> bool:
    while isinstance(node, ast.Attribute):
        node = node.value
    return isinstance(node, ast.Name)


def _walk_own(function: ast.AST) -> Iterable[ast.AST]:
    """Nodes of one function body, excluding nested function and class bodies."""

    stack = list(ast.iter_child_nodes(function))
    while stack:
        node = stack.pop(0)
        yield node
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        stack.extend(ast.iter_child_nodes(node))


# --- enumeration of validated profile keys from the runtime model tree -----------------------


def _model_classes(annotation: object, found: list[type[BaseModel]]) -> None:
    origin = typing.get_origin(annotation)
    if origin is typing.Literal:
        return
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        found.append(annotation)
        return
    for argument in typing.get_args(annotation):
        if argument is not Ellipsis:
            _model_classes(argument, found)


def _defining_model(model: type[BaseModel], name: str) -> type[BaseModel]:
    for candidate in model.__mro__:
        if issubclass(candidate, BaseModel) and name in inspect.get_annotations(candidate):
            return candidate
    return model


def qualified_name(model: type) -> str:
    return f"{model.__module__}.{model.__qualname__}"


@dataclass
class KeyTree:
    """Every key reachable from the roots, with the profile paths that reach it."""

    paths: dict[KeyRef, list[str]] = field(default_factory=dict)
    classes: dict[str, type[BaseModel]] = field(default_factory=dict)

    def keys(self) -> list[KeyRef]:
        return sorted(self.paths)


def enumerate_keys(roots: Mapping[str, type[BaseModel]]) -> KeyTree:
    """Walk model annotations from each named root; follow unions, containers and inheritance."""

    tree = KeyTree()

    def walk(model: type[BaseModel], path: str, active: frozenset[type]) -> None:
        tree.classes.setdefault(qualified_name(model), model)
        for name, info in model.model_fields.items():
            owner = _defining_model(model, name)
            key = KeyRef(qualified_name(owner), name)
            tree.classes.setdefault(key.owner, owner)
            location = f"{path}.{name}" if path else name
            paths = tree.paths.setdefault(key, [])
            if len(paths) < 6:
                paths.append(location)
            children: list[type[BaseModel]] = []
            _model_classes(info.annotation, children)
            for child in children:
                if child not in active:
                    walk(child, location, active | {model})

    for label, root in roots.items():
        walk(root, label, frozenset())
    return tree


# --- verdicts -----------------------------------------------------------------------------------

EFFECTIVE = "effective"


@dataclass(frozen=True)
class Verdict:
    """Whether one key can change behaviour, and the evidence for the answer."""

    key: KeyRef
    status: str  # EFFECTIVE or "ignored:<why>"
    via: str  # runtime, hop, derivation, mapping or resolved
    sites: tuple[Site, ...]

    @property
    def effective(self) -> bool:
        return self.status == EFFECTIVE


def _derivation_is_live(
    function: str,
    derivations: Collection[str],
    result: ScanResult,
    grouped: Mapping[tuple[str, str], list[Site]],
    seen: set[str],
) -> bool:
    """A reviewed derivation is live when runtime code calls it or reads it (a property), or when
    another live derivation does."""

    if function in seen:
        return False
    seen.add(function)
    if result.callers.get(function):
        return True
    owner, _, name = function.rpartition(".")
    for site in grouped.get((owner, name), ()):
        if site.kind in {"runtime", "hop"}:
            return True
        caller = f"{site.module}.{site.function}"
        if (
            site.kind == "config-internal"
            and caller in derivations
            and _derivation_is_live(caller, derivations, result, grouped, seen)
        ):
            return True
    return any(
        caller in derivations and _derivation_is_live(caller, derivations, result, grouped, seen)
        for caller in result.internal_callers.get(function, ())
    )


def evaluate(
    keys: Iterable[KeyRef],
    result: ScanResult,
    *,
    derivations: Collection[str] = (),
    mapped: Collection[KeyRef] = (),
    resolved: Collection[KeyRef] = (),
) -> dict[KeyRef, Verdict]:
    """Apply the effect rules to every key.

    ``derivations``: reviewed function ids (``module.qualname``) whose output runtime code uses.
    ``mapped``: keys with a reviewed consumer row for chains the tracker cannot follow.
    ``resolved``: keys whose resolved value (an entry of the resolved settings) a runtime module
    reads; the per-key output of ``resolve_runtime_settings`` (F2).
    """

    grouped = result.by_target()
    verdicts: dict[KeyRef, Verdict] = {}
    for key in keys:
        sites = tuple(grouped.get((key.owner, key.field), ()))
        via = ""
        if any(site.kind == "runtime" for site in sites):
            via = "runtime"
        elif any(
            site.kind == "hop"
            and site.hop is not None
            and any(dest.kind == "runtime" for dest in grouped.get(site.hop, ()))
            for site in sites
        ):
            via = "hop"
        elif any(
            site.kind == "config-internal"
            and f"{site.module}.{site.function}" in derivations
            and _derivation_is_live(
                f"{site.module}.{site.function}", derivations, result, grouped, set()
            )
            for site in sites
        ):
            via = "derivation"
        elif key in mapped:
            via = "mapping"
        elif key in resolved:
            via = "resolved"
        if via:
            verdicts[key] = Verdict(key, EFFECTIVE, via, sites)
            continue
        kinds = sorted({site.kind for site in sites})
        reason = (
            "no-read"
            if not kinds
            else "+".join(
                {"hop": "hop-unread", "config-internal": "internal"}.get(kind, kind)
                for kind in kinds
            )
        )
        verdicts[key] = Verdict(key, f"ignored:{reason}", "", sites)
    return verdicts


def _int_index(node: ast.expr) -> int | None:
    """A literal int subscript, including ``-1`` (parsed as ``UnaryOp(USub, Constant(1))``)."""

    sign = 1
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        sign, node = -1, node.operand
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return sign * node.value
    return None


# --- reviewed-row verification helpers ----------------------------------------------------------


def is_single_value_literal(annotation: object) -> bool:
    """True when the annotation admits exactly one value (``Literal["x"]``, optionally wrapped)."""

    origin = typing.get_origin(annotation)
    if origin is typing.Literal:
        return len(typing.get_args(annotation)) == 1
    if origin is typing.Annotated:
        return is_single_value_literal(typing.get_args(annotation)[0])
    if origin in (typing.Union, types.UnionType):
        parts = [part for part in typing.get_args(annotation) if part is not type(None)]
        return len(parts) == 1 and is_single_value_literal(parts[0])
    return False


def module_for_file(index: ProjectIndex, relative_file: str) -> ModuleInfo | None:
    """The module whose path ends with ``image_correction/<relative_file>``."""

    wanted = f"{ROOT_PACKAGE}/{relative_file}"
    return next((info for info in index.modules.values() if info.path.endswith(wanted)), None)


def find_function(
    index: ProjectIndex, module: ModuleInfo, qualname: str
) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    owner, _, name = qualname.rpartition(".")
    if not owner:
        return module.functions.get(name)
    class_qname = module.classes.get(owner)
    info = index.classes.get(class_qname) if class_qname else None
    return info.methods.get(name) if info else None


def mentions_token(module: ModuleInfo, node: ast.AST | None, token: str) -> bool:
    """Whether the node reads ``token`` as an attribute, a string constant or a keyword name."""

    if node is None:
        return False
    for child in ast.walk(node):
        if isinstance(child, ast.Attribute) and child.attr == token:
            return True
        if isinstance(child, ast.Constant) and child.value == token:
            return True
        if isinstance(child, ast.keyword) and child.arg == token:
            return True
        if isinstance(child, ast.Name) and child.id == token:
            return True
    return False


def reads_field_by_name(
    module: ModuleInfo,
    node: ast.AST | None,
    name: str,
    table_modules: Iterable[ModuleInfo] = (),
) -> bool:
    """A mapped consumer reads ``name`` by attribute or literal, or reads every field of its class
    through a dynamic ``getattr`` whose name table (a module-level literal in the consumer module
    or in ``table_modules``) lists it."""

    if node is None:
        return False
    for child in ast.walk(node):
        # Reviewed mappings may pass a literal field name to an existing accessor.
        if isinstance(child, ast.Call) and any(
            (isinstance(argument, ast.Constant) and argument.value == name)
            or (
                isinstance(argument, ast.JoinedStr)
                and any(
                    isinstance(part, ast.Constant) and part.value == name
                    for part in argument.values
                )
            )
            for argument in (*child.args, *(keyword.value for keyword in child.keywords))
        ):
            return True
        if (
            isinstance(child, ast.Attribute)
            and isinstance(child.ctx, ast.Load)
            and child.attr == name
        ):
            return True
        if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load) and child.id == name:
            return True
        if (
            isinstance(child, ast.Subscript)
            and isinstance(child.ctx, ast.Load)
            and isinstance(child.slice, ast.Constant)
            and child.slice.value == name
        ):
            return True
        if (
            isinstance(child, ast.Call)
            and isinstance(child.func, ast.Name)
            and child.func.id == "getattr"
            and len(child.args) >= 2
            and isinstance(child.args[1], ast.Constant)
            and child.args[1].value == name
        ):
            return True
    dynamic = any(
        isinstance(child, ast.Call)
        and isinstance(child.func, ast.Name)
        and child.func.id == "getattr"
        and len(child.args) >= 2
        and not isinstance(child.args[1], ast.Constant)
        for child in ast.walk(node)
    )
    return dynamic and any(
        mentions_token(table, table.tree, name) for table in (module, *table_modules)
    )

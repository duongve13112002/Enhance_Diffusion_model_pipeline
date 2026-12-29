"""Capability-based JSON/YAML and framework-body inventory, independent of line numbers."""

from __future__ import annotations

import ast
import re
from collections import Counter
from pathlib import Path
from typing import Any

PARSER_METHODS = frozenset(
    {
        "raw_decode",
        "model_validate_json",
        "validate_json",
        "json",
        "parse_raw",
        "parse_file",
        "receive_json",
        "api_route",
        "add_api_route",
        "add_api_websocket_route",
    }
)
BOUNDED = frozenset({"loads_bounded", "validate_json_bounded", "decode_string_token"})
BOUNDED_ORIGINS = frozenset(f"image_correction.json_depth.{name}" for name in BOUNDED)
UNKNOWN = "UNKNOWN-PARSER-CAPABILITY"
# Parser modules whose members are enumerated below. Everything else reachable from them
# is a parser capability the resolver cannot prove bounded.
PARSER_MODULES = frozenset({"json", "orjson", "ujson", "yaml", "pydantic_core"})
# Parser libraries with no resolver support: any import or reference is refused outright.
REFUSED_ROOTS = frozenset(
    {
        "simplejson",
        "rapidjson",
        "ijson",
        "jiter",
        "msgspec",
        "ruamel",
        "json5",
        "hjson",
        "demjson",
        "demjson3",
        "jsonpickle",
        "json_repair",
        "jsonlines",
    }
)
PARSER_ROOTS = PARSER_MODULES | REFUSED_ROOTS
# Members of a parser module that cannot decode untrusted input (encoders, error types,
# BOM sniffing, event and dumper classes). Any other member of a parser module is a
# reference the sweep must account for.
SAFE_MEMBERS = frozenset(
    {
        "json.dumps",
        "json.dump",
        "json.JSONEncoder",
        "json.JSONDecodeError",
        "json.decoder.JSONDecodeError",
        "json.detect_encoding",
        "yaml.YAMLError",
        "yaml.MarkedYAMLError",
        "yaml.SafeDumper",
        "yaml.Dumper",
        "yaml.dump",
        "yaml.safe_dump",
        "yaml.dump_all",
        "yaml.safe_dump_all",
        "yaml.AliasEvent",
        # PyYAML 6.0.3: passive event types and an error class, not constructors
        # capable of decoding input (yaml/events.py; constructor.py:16).
        "yaml.MappingStartEvent",
        "yaml.SequenceStartEvent",
        "yaml.constructor.ConstructorError",
        # PyYAML 6.0.3 nodes.py: passive composed-node classes the strict loader's call-limit
        # spelling rule reads (isinstance checks, tag and style); they decode nothing.
        "yaml.ScalarNode",
        "yaml.MappingNode",
        "orjson.dumps",
        "orjson.JSONDecodeError",
        "orjson.JSONEncodeError",
        "ujson.dumps",
        "ujson.dump",
        "ujson.JSONDecodeError",
        "pydantic_core.PydanticCustomError",
        "pydantic_core.ValidationError",
        "pydantic_core.PydanticUndefined",
        "pydantic_core.to_json",
        "pydantic_core.to_jsonable_python",
    }
)
# Loader classes: a subclass carries the parser into its own methods.
LOADER_CLASSES = frozenset(
    f"yaml.{prefix}{name}Loader"
    for prefix in ("", "C")
    for name in ("Safe", "Full", "Base", "Unsafe", "")
)
DYNAMIC_IMPORTS = frozenset(
    {
        "__import__",
        "builtins.__import__",
        "importlib.__import__",
        "importlib.import_module",
    }
)
DYNAMIC_CODE = frozenset({"eval", "exec", "builtins.eval", "builtins.exec"})
NON_BODY_DEFAULTS = frozenset(
    {"Depends", "Security", "Query", "Header", "Cookie", "Path", "Form", "File"}
)
DOTTED_NAME = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*")
NAMESPACE_CALLS = frozenset({"globals", "locals", "vars", "builtins.globals", "builtins.locals"})
NAMESPACE_ATTRIBUTES = frozenset({"sys.modules", "builtins.__dict__"})
# Type spellings FastAPI treats as a request body when they annotate a handler parameter.
BODY_SEEDS = frozenset(
    {
        "BaseModel",
        "RootModel",
        "TypedDict",
        "dict",
        "list",
        "Dict",
        "List",
        "Mapping",
        "MutableMapping",
        "Sequence",
        "MutableSequence",
    }
)
SDK_METHODS = (
    ".chat.completions.create",
    ".embeddings.create",
    ".images.edit",
    ".interactions.create",
)


def spelled(node: ast.AST) -> str:
    """``ast.unparse(node)``, kept on the node: the sweep asks for one spelling many times.

    The trees are never edited after parsing, so the stored text stays true. It is kept on the
    node itself (not in a table keyed by ``id``) because short-lived nodes can reuse an id.
    """
    cached = getattr(node, "_spelling", None)
    if cached is None:
        cached = ast.unparse(node)
        setattr(node, "_spelling", cached)  # noqa: B010 (not a declared field of the node)
    return str(cached)


def all_nodes(tree: ast.AST) -> list[ast.AST]:
    """``ast.walk(tree)`` in its own order, listed once per tree and kept on the tree.

    The sweep passes over each whole module many times; walking it again each time made the
    closed inventory outgrow the CI stall limit as the package grew.
    """
    cached: list[ast.AST] | None = getattr(tree, "_nodes", None)
    if cached is None:
        cached = list(ast.walk(tree))
        setattr(tree, "_nodes", cached)  # noqa: B010
    return cached


def binding_nodes(tree: ast.AST) -> list[ast.AST]:
    """The nodes ``close_body_names`` reads (classes, from-imports, assignments), in walk order."""
    cached: list[ast.AST] | None = getattr(tree, "_binding_nodes", None)
    if cached is None:
        cached = [
            node
            for node in all_nodes(tree)
            if isinstance(node, (ast.ClassDef, ast.ImportFrom, ast.Assign))
        ]
        setattr(tree, "_binding_nodes", cached)  # noqa: B010
    return cached


def last_segment(expression: ast.expr) -> str:
    return spelled(expression).split("[")[0].rsplit(".", 1)[-1]


def model_expression(
    annotation: ast.expr, names: set[str], opaque: set[str], *, forward_refs: bool = True
) -> bool:
    """True when an annotation can be a request body type; unresolvable forms say True.

    ``forward_refs`` reads string constants as annotations; alias discovery turns it off
    because an ordinary string value is not a type.
    """
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        if not forward_refs:
            return False
        try:
            return model_expression(ast.parse(annotation.value, mode="eval").body, names, opaque)
        except SyntaxError:
            return True  # An unresolvable body annotation cannot prove safety.
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        return model_expression(
            annotation.left, names, opaque, forward_refs=forward_refs
        ) or model_expression(annotation.right, names, opaque, forward_refs=forward_refs)
    if isinstance(annotation, ast.Subscript):
        if last_segment(annotation.value) == "Annotated":
            item = (
                annotation.slice.elts[0]
                if isinstance(annotation.slice, ast.Tuple)
                else annotation.slice
            )
            return model_expression(item, names, opaque, forward_refs=forward_refs)
        return model_expression(annotation.value, names, opaque, forward_refs=forward_refs) or any(
            model_expression(child, names, opaque, forward_refs=forward_refs)
            for child in ast.walk(annotation.slice)
            if isinstance(child, (ast.Name, ast.Attribute))
        )
    if isinstance(annotation, ast.Name):
        return annotation.id in names or annotation.id in opaque
    if isinstance(annotation, ast.Attribute):
        return annotation.attr in names
    return False


def close_body_names(trees: list[ast.AST], names: set[str]) -> set[str]:
    """Close body type names over subclasses, dataclasses, imports and plain aliases."""
    names = set(names)
    while True:
        additions: set[str] = set()
        for tree in trees:
            for node in binding_nodes(tree):
                if isinstance(node, ast.ClassDef) and (
                    any(last_segment(base) in names for base in node.bases)
                    or any(
                        last_segment(
                            decorator.func if isinstance(decorator, ast.Call) else decorator
                        )
                        == "dataclass"
                        for decorator in node.decorator_list
                    )
                ):
                    additions.add(node.name)
                elif isinstance(node, ast.ImportFrom):
                    additions |= {
                        item.asname or item.name for item in node.names if item.name in names
                    }
                elif isinstance(node, ast.Assign) and model_expression(
                    node.value, names, set(), forward_refs=False
                ):
                    additions |= {
                        target.id for target in node.targets if isinstance(target, ast.Name)
                    }
        if additions <= names:
            return names
        names |= additions


def inventory(source: Path) -> list[dict[str, Any]]:
    trees = {path.name: ast.parse(path.read_text(encoding="utf-8")) for path in source.glob("*.py")}
    model_names = close_body_names(list(trees.values()), set(BODY_SEEDS))
    rows: list[dict[str, Any]] = []
    for filename, tree in sorted(trees.items()):
        rows.extend(tree_inventory(filename, tree, model_names))
    return rows


def tree_inventory(filename: str, tree: ast.AST, model_names: set[str]) -> list[dict[str, Any]]:
    """Inventory every parser capability in one module.

    Invariant: the closed gate passes only when every reference to a parser origin is
    consumed by a recorded row or a proven alias flow. Unproven references emit
    ``UNKNOWN-PARSER-CAPABILITY``; resolving more spellings is optional, refusing the
    rest is mandatory.
    """
    body_names = close_body_names([tree], set(model_names) | set(BODY_SEEDS))
    # Module-level names bound by a call (type(), create_model(), NewType...) may hide a model.
    opaque_types = {
        target.id
        for node in getattr(tree, "body", [])
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    # Retain all possible origins on rebinding: lexical shadowing must never erase
    # a parser capability. Unsupported flows stay visible as UNKNOWN inventory rows.
    aliases: dict[str, set[str]] = {}
    package_modules: set[str] = set()  # Relative imports of sibling modules.
    for node in all_nodes(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                aliases.setdefault(item.asname or item.name.split(".")[0], set()).add(
                    item.name if item.asname else item.name.split(".")[0]
                )
        elif isinstance(node, ast.ImportFrom):
            for item in node.names:
                module = node.module or ""
                # `from anywhere import json` re-exports the parser module itself.
                origin = (
                    item.name
                    if item.name in PARSER_ROOTS and module.split(".")[0] not in PARSER_ROOTS
                    else ".".join(part for part in (module, item.name) if part)
                )
                aliases.setdefault(item.asname or item.name, set()).add(origin)
                if node.level:
                    package_modules.add(origin)

    def join_origin(base: str, attribute: str) -> str:
        if base == UNKNOWN:
            return UNKNOWN
        if attribute in PARSER_ROOTS and (
            base.startswith("image_correction") or base in package_modules
        ):
            return attribute  # A package module that re-exports a parser module is that module.
        return f"{base}.{attribute}"

    def capability(origin: str) -> bool:
        method = origin.rsplit(".", 1)[-1]
        return (
            origin == UNKNOWN
            or origin in BOUNDED_ORIGINS
            or method in BOUNDED
            or method in PARSER_METHODS
            or origin
            in {
                "json.loads",
                "json.load",
                "pydantic_core.from_json",
                "yaml.compose",
                "yaml.compose_all",
            }
            or (origin.startswith(("orjson.", "ujson.", "yaml.")) and "load" in method)
            or ("JSONDecoder" in origin and method in {"decode", "raw_decode"})
            or any(origin.endswith(suffix) for suffix in SDK_METHODS)
        )

    def flowable(origin: str) -> bool:
        # Origins an alias may carry; later uses of the alias are recorded rows or references.
        return capability(origin) or origin.endswith("JSONDecoder") or origin in PARSER_MODULES

    def tracked_origin(origin: str) -> bool:
        # Only dotted identifiers derive from imports; other spellings are call results.
        return flowable(origin) or (
            DOTTED_NAME.fullmatch(origin) is not None
            and origin.split(".")[0] in PARSER_ROOTS
            and origin not in SAFE_MEMBERS
        )

    def resolve(expression: ast.expr) -> set[str]:
        spelling = spelled(expression)
        if spelling in aliases:
            return {UNKNOWN} if UNKNOWN in aliases[spelling] else aliases[spelling]
        if isinstance(expression, ast.Attribute):
            return {join_origin(base, expression.attr) for base in resolve(expression.value)}
        if isinstance(expression, ast.Subscript) and carries_capability(expression.value):
            return {UNKNOWN}
        if isinstance(expression, ast.Call):
            functions = resolve(expression.func)
            if functions <= {"getattr", "builtins.getattr"} and len(expression.args) >= 2:
                attribute = expression.args[1]
                if isinstance(attribute, ast.Constant) and isinstance(attribute.value, str):
                    return {
                        join_origin(base, attribute.value) for base in resolve(expression.args[0])
                    }
                # Dynamic attribute lookup on a parser namespace is never provably bounded.
                if any(
                    base in PARSER_ROOTS
                    or base.endswith("JSONDecoder")
                    or base.rsplit(".", 1)[-1] in body_names
                    for base in resolve(expression.args[0])
                ):
                    return {UNKNOWN}
                return {spelling}
            if "functools.partial" in functions and expression.args:
                return resolve(expression.args[0])
            constructors = {name for name in functions if name.endswith("JSONDecoder")}
            if constructors:
                return constructors
        return {spelling}

    def carries_capability(expression: ast.expr) -> bool:
        # The result of a parser call is data, whatever its spelling (the call text of a
        # ``yaml.load(...)`` result would otherwise match the ``yaml.*load*`` origin rule below
        # and read as a parser). The call itself stays a recorded inventory row.
        if isinstance(expression, ast.Call) and any(
            capability(origin) for origin in resolve(expression.func)
        ):
            return False
        origins = resolve(expression)
        if any(
            capability(origin) or origin.endswith("JSONDecoder") or origin in PARSER_ROOTS
            for origin in origins
        ):
            return True
        if isinstance(expression, ast.Call) and any(
            capability(origin) for origin in resolve(expression.func)
        ):
            return False  # Parser results are data, not escaping callables.
        if isinstance(expression, ast.Attribute):
            return False  # A non-parser member of a parser module is not a capability.
        return any(
            carries_capability(child)
            for child in ast.iter_child_nodes(expression)
            if isinstance(child, ast.expr)
        )

    def decoder_annotation(annotation: ast.expr) -> set[str]:
        if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
            try:
                annotation = ast.parse(annotation.value, mode="eval").body
            except SyntaxError:
                return {UNKNOWN}
        return {
            origin
            for child in ast.walk(annotation)
            if isinstance(child, (ast.Name, ast.Attribute))
            for origin in resolve(child)
            if origin.endswith("JSONDecoder")
        }

    # Propagate imports through name/attribute assignments, bound methods,
    # constructor annotations, decoder subclasses and callable factories until closure.
    assignment_count = sum(
        isinstance(node, (ast.Assign, ast.AnnAssign, ast.arg, ast.ClassDef))
        for node in all_nodes(tree)
    )
    for _iteration in range(assignment_count + 1):
        changed = False
        for node in all_nodes(tree):
            targets: list[ast.expr] = []
            origins: set[str] = set()
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if node.value is not None:
                    origins |= resolve(node.value)
                    if carries_capability(node.value) and not any(
                        capability(origin) or origin.endswith("JSONDecoder") for origin in origins
                    ):
                        origins = {UNKNOWN}
                if isinstance(node, ast.AnnAssign) and node.annotation:
                    origins |= decoder_annotation(node.annotation)
            elif isinstance(node, ast.arg) and node.annotation:
                targets = [ast.Name(id=node.arg)]
                origins = decoder_annotation(node.annotation)
            elif isinstance(node, ast.ClassDef):
                # A decoder subclass keeps the decoder's parse methods.
                targets = [ast.Name(id=node.name)]
                origins = {
                    origin
                    for base in node.bases
                    for origin in resolve(base)
                    if origin.endswith("JSONDecoder")
                }
            for target in targets:
                # Only parser-related origins matter. Ordinary assignments must
                # not produce a general expression expansion or cycles.
                tracked = {name for name in origins if flowable(name)}
                if (
                    isinstance(node, (ast.Assign, ast.AnnAssign))
                    and node.value is not None
                    and not tracked
                    and any(capability(origin) for origin in aliases.get(spelled(target), set()))
                ):
                    tracked = {UNKNOWN}
                if (
                    tracked
                    and isinstance(node, (ast.Assign, ast.AnnAssign))
                    and node.value is not None
                    and any(
                        spelled(child) == spelled(target)
                        for child in ast.walk(node.value)
                        if isinstance(child, (ast.Name, ast.Attribute))
                    )
                ):
                    tracked = {UNKNOWN}
                prior = aliases.setdefault(spelled(target), set()) if tracked else set()
                if not tracked <= prior:
                    prior |= tracked
                    changed = True
        if not changed:
            break
    else:
        # An alias cycle or unsupported expanding flow is a rejected capability,
        # not a reason to hang or omit the module from the closed gate.
        raise ValueError(f"unresolved parser capability cycle in {filename}")
    parents = {
        child: parent for parent in all_nodes(tree) for child in ast.iter_child_nodes(parent)
    }
    counts: Counter[tuple[str, str]] = Counter()
    rows: list[dict[str, Any]] = []

    def record(node: ast.AST, parser: str, details: dict[str, Any]) -> None:
        current = node
        functions = [node.name] if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else []
        while current in parents:
            current = parents[current]
            if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
                functions.append(current.name)
        owner = ".".join(reversed(functions)) or "<module>"
        counts[owner, parser] += 1
        rows.append(
            {
                "file": filename,
                "function": owner,
                "parser": parser,
                "ordinal": counts[owner, parser],
                **details,
            }
        )

    def is_model(annotation: ast.expr) -> bool:
        return model_expression(annotation, body_names, opaque_types)

    functions = {
        node.name: node
        for node in all_nodes(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }

    def dependency_body(value: ast.expr, seen: frozenset[str] = frozenset()) -> bool:
        for child in ast.walk(value):
            if not isinstance(child, ast.Call):
                continue
            names = {name.rsplit(".", 1)[-1] for name in resolve(child.func)}
            if "Body" in names:
                return True
            if "Depends" not in names:
                continue
            endpoint = (
                child.args[0]
                if child.args
                else next(
                    (keyword.value for keyword in child.keywords if keyword.arg == "dependency"),
                    None,
                )
            )
            if endpoint is None or is_model(endpoint):
                return True
            name = spelled(endpoint)
            function = functions.get(name)
            if function is None or name in seen:
                return True  # Unresolved dependency is never silently excluded.
            parameters = function.args.posonlyargs + function.args.args + function.args.kwonlyargs
            if any(arg.annotation and is_model(arg.annotation) for arg in parameters):
                return True
            defaults = function.args.defaults + [v for v in function.args.kw_defaults if v]
            if any(dependency_body(default, seen | {name}) for default in defaults):
                return True
        return False

    registrations = {
        spelled(argument.value)
        for call in all_nodes(tree)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr in {"add_api_route", "add_api_websocket_route"}
        for argument in call.keywords
        if argument.arg == "endpoint"
    }
    registrations |= {
        spelled(call.args[1])
        for call in all_nodes(tree)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr in {"add_api_route", "add_api_websocket_route"}
        and len(call.args) >= 2
    }

    def ids(expression: ast.AST) -> set[int]:
        return {id(child) for child in ast.walk(expression)}

    def statement_unknown(node: ast.AST) -> bool:
        if isinstance(node, ast.Return):
            return node.value is not None and carries_capability(node.value)
        return (
            isinstance(node, (ast.Assign, ast.AnnAssign))
            and node.value is not None
            and carries_capability(node.value)
            and any(
                not isinstance(target, (ast.Name, ast.Attribute))
                for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
            )
        )

    def call_parsers(node: ast.Call) -> list[str]:
        return sorted(origin for origin in resolve(node.func) if capability(origin))

    def call_escape(node: ast.Call) -> bool:
        origins = resolve(node.func)
        # Passing a parser to an arbitrary higher-order function is an unproven
        # capability escape even when its returned name is unused.
        return (
            not call_parsers(node)
            and (
                any(carries_capability(arg) for arg in node.args)
                or any(carries_capability(keyword.value) for keyword in node.keywords)
            )
            and not origins <= {"getattr", "builtins.getattr", "functools.partial"}
        )

    def safe_constant(value: ast.expr) -> bool:
        # A string constant, or a conditional whose every branch is one.
        if isinstance(value, ast.IfExp):
            return safe_constant(value.body) and safe_constant(value.orelse)
        if not (isinstance(value, ast.Constant) and isinstance(value.value, str)):
            return False
        parts = value.value.split(".")
        return not any(part in PARSER_ROOTS or part.startswith("json") for part in parts)

    def safe_module_name(argument: ast.expr) -> bool:
        if not isinstance(argument, ast.Name):
            return safe_constant(argument)
        # A local name is proven only when its enclosing function binds it solely by plain
        # assignments of safe constants; any other binding form (parameter, loop, with,
        # walrus, augmented, global or nonlocal) leaves the module unproven.
        scope: ast.AST | None = None
        current: ast.AST = argument
        while current in parents:
            current = parents[current]
            if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                scope = current
                break
        if scope is None:
            return False
        name = argument.id
        values: list[ast.expr] = []
        # Walk only this function's own scope: nested functions, lambdas and classes
        # have their own namespaces, but their names bind here.
        stack: list[ast.AST] = list(ast.iter_child_nodes(scope))
        while stack:
            child = stack.pop()
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if child.name == name:
                    return False
                continue
            if isinstance(child, ast.Lambda):
                continue
            stack.extend(ast.iter_child_nodes(child))
            # Binding forms that store the target as a string, not an ast.Name node.
            if (
                (isinstance(child, ast.arg) and child.arg == name)
                or (isinstance(child, (ast.Global, ast.Nonlocal)) and name in child.names)
                or (
                    isinstance(child, ast.alias)
                    and (child.asname or child.name.split(".")[0]) == name
                )
                or (
                    isinstance(child, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar))
                    and child.name == name
                )
                or (isinstance(child, ast.MatchMapping) and child.rest == name)
            ):
                return False
            if isinstance(child, ast.Name) and child.id == name and child is not argument:
                parent = parents.get(child)
                if isinstance(child.ctx, ast.Load):
                    continue
                value: ast.expr | None = None
                if (isinstance(parent, ast.Assign) and child in parent.targets) or (
                    isinstance(parent, ast.AnnAssign) and parent.target is child
                ):
                    value = parent.value
                if value is None:
                    return False
                values.append(value)
        return bool(values) and all(safe_constant(value) for value in values)

    def dynamic_escape(node: ast.Call) -> bool:
        """Dynamic imports, evaluated code and namespace dictionaries reach any parser."""
        origins = resolve(node.func)
        if origins & DYNAMIC_IMPORTS:
            return not (node.args and safe_module_name(node.args[0]))
        if origins & DYNAMIC_CODE:
            return True
        # A no-argument namespace dictionary exposes every parser bound in its scope.
        return (
            bool(origins & NAMESPACE_CALLS)
            and not node.args
            and not node.keywords
            and scope_binds_parser(node)
        )

    def scope_binds_parser(node: ast.AST) -> bool:
        scope: ast.AST = tree
        current = node
        while current in parents:
            current = parents[current]
            if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                scope = current
                break
        return any(
            (
                isinstance(child, ast.Import)
                and any(item.name in PARSER_ROOTS for item in child.names)
            )
            or (isinstance(child, ast.ImportFrom) and (child.module or "") in PARSER_ROOTS)
            or (
                isinstance(child, (ast.Assign, ast.AnnAssign, ast.NamedExpr))
                and child.value is not None
                and carries_capability(child.value)
            )
            for child in ast.walk(scope)
        ) or (scope is tree and has_parser_import)

    has_parser_import = any(
        origin.split(".")[0] in PARSER_ROOTS for origins in aliases.values() for origin in origins
    )
    annotated: set[int] = set()
    for node in all_nodes(tree):
        annotation = (
            node.returns
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            else node.annotation
            if isinstance(node, (ast.arg, ast.AnnAssign))
            else None
        )
        if annotation is not None:
            annotated |= ids(annotation)

    def spine(expression: ast.expr) -> list[ast.expr]:
        """Sub-expressions through which an assignment copies a callable into its alias."""
        found = [expression]
        if isinstance(expression, ast.Call):
            functions_ = resolve(expression.func)
            if (
                functions_ <= {"getattr", "builtins.getattr"} or "functools.partial" in functions_
            ) and expression.args:
                found += spine(expression.args[0])
        elif isinstance(expression, (ast.List, ast.Tuple, ast.Set)):
            found += [item for element in expression.elts for item in spine(element)]
        elif isinstance(expression, ast.Dict):
            found += [
                item
                for element in [*expression.keys, *expression.values]
                if element is not None
                for item in spine(element)
            ]
        elif isinstance(expression, ast.IfExp):
            found += spine(expression.body) + spine(expression.orelse)
        elif isinstance(expression, ast.BoolOp):
            found += [item for value in expression.values for item in spine(value)]
        elif isinstance(expression, (ast.Subscript, ast.Starred)):
            found += spine(expression.value)
        return found

    # A parser reference is accounted for when a recorded row covers it (call_consumed:
    # the callee of a recorded call; all_consumed: a whole recorded UNKNOWN site) or a
    # live alias flow carries it (spine_consumed). An alias is live only when some
    # recorded call goes through it; an alias nothing calls (for example one exported to
    # another module) leaves its source reference unproven. Anything else is unproven.
    call_consumed: set[int] = set()
    all_consumed: set[int] = set()
    spine_consumed: set[int] = set()
    used: set[str] = set()
    flows: list[tuple[set[str], list[ast.expr]]] = []

    def note_uses(expression: ast.AST) -> None:
        used.update(
            spelled(child)
            for child in ast.walk(expression)
            if isinstance(child, (ast.Name, ast.Attribute))
        )

    for node in all_nodes(tree):
        if statement_unknown(node):
            all_consumed |= ids(node)
        elif isinstance(node, ast.Call):
            origins = resolve(node.func)
            if call_parsers(node):
                call_consumed |= ids(node.func)
                note_uses(node.func)
                if origins <= BOUNDED_ORIGINS:
                    # A decoder instance handed straight to a reviewed bounded helper (the
                    # one decode_string_token consumes) is bounded by that helper. Any other
                    # argument expression stays subject to the sweep.
                    for argument in [*node.args, *(keyword.value for keyword in node.keywords)]:
                        if isinstance(argument, (ast.Name, ast.Attribute)) and all(
                            origin.endswith("JSONDecoder") for origin in resolve(argument)
                        ):
                            all_consumed.add(id(argument))
                            note_uses(argument)
            elif dynamic_escape(node) or call_escape(node):
                all_consumed |= ids(node)
            elif any(origin.endswith("JSONDecoder") for origin in origins):
                note_uses(node.func)  # A decoder alias used as a constructor.
        elif isinstance(node, ast.ClassDef):
            for base in node.bases:
                if any(
                    origin.endswith("JSONDecoder") or origin in LOADER_CLASSES
                    for origin in resolve(base)
                ):
                    all_consumed |= ids(base)
        if (
            isinstance(node, (ast.Assign, ast.AnnAssign))
            and node.value is not None
            and all(
                isinstance(target, (ast.Name, ast.Attribute))
                for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
            )
        ):
            flows.append(
                (
                    {
                        spelled(target)
                        for target in (
                            node.targets if isinstance(node, ast.Assign) else [node.target]
                        )
                    },
                    spine(node.value),
                )
            )
    live: set[int] = set()
    while True:
        grown = False
        for index, (spellings, carried) in enumerate(flows):
            if index not in live and spellings & used:
                live.add(index)
                grown = True
                for expression in carried:
                    note_uses(expression)
                    spine_consumed.add(id(expression))
                    if isinstance(expression, ast.Call):
                        call_consumed |= ids(expression.func)
        if not grown:
            break

    def accounted(node: ast.expr, origins: set[str]) -> bool:
        return (
            id(node) in all_consumed
            or id(node) in call_consumed
            or (
                id(node) in spine_consumed
                and all(flowable(origin) for origin in origins if tracked_origin(origin))
            )
        )

    for node in sorted(
        all_nodes(tree),
        key=lambda value: (getattr(value, "lineno", 0), getattr(value, "col_offset", 0)),
    ):
        if statement_unknown(node):
            record(node, UNKNOWN, {"call": spelled(node), "bounded": False})
        elif isinstance(node, ast.Call):
            origins = resolve(node.func)
            parsers = call_parsers(node)
            for origin in parsers:
                bounded = origins <= BOUNDED_ORIGINS
                parser = origin.rsplit(".", 1)[-1] if bounded else origin
                record(node, parser, {"call": spelled(node), "bounded": bounded})
            if not parsers and (dynamic_escape(node) or call_escape(node)):
                record(node, UNKNOWN, {"call": spelled(node), "bounded": False})
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if (filename, node.name) in {
                ("prompt_segments.py", "_json_pieces"),
                ("reviewed_ledger.py", "_json_tree"),
            }:
                guards = [
                    child
                    for child in ast.walk(node)
                    if isinstance(child, ast.Call) and spelled(child.func) == "require_json_depth"
                ]
                record(
                    node,
                    "CUSTOM-JSON",
                    {
                        "call": spelled(guards[0]) if guards else node.name + "(raw)",
                        "bounded": bool(guards),
                    },
                )
            route = (
                any(
                    isinstance(decorator, ast.Call)
                    and isinstance(decorator.func, ast.Attribute)
                    and decorator.func.attr
                    in {
                        "get",
                        "post",
                        "put",
                        "patch",
                        "delete",
                        "head",
                        "options",
                        "api_route",
                        "websocket",
                    }
                    for decorator in node.decorator_list
                )
                or node.name in registrations
            )
            if route:
                arguments = node.args.posonlyargs + node.args.args + node.args.kwonlyargs
                defaults = (
                    dict(
                        zip(
                            [arg.arg for arg in node.args.args[-len(node.args.defaults) :]],
                            node.args.defaults,
                            strict=False,
                        )
                    )
                    if node.args.defaults
                    else {}
                )
                defaults.update(
                    {
                        arg.arg: value
                        for arg, value in zip(
                            node.args.kwonlyargs, node.args.kw_defaults, strict=True
                        )
                        if value is not None
                    }
                )
                for argument in arguments:
                    value = defaults.get(argument.arg)
                    dependency = (value is not None and dependency_body(value)) or (
                        argument.annotation is not None and dependency_body(argument.annotation)
                    )
                    # FastAPI resolves a Depends/Query/Header/... default outside the body, so
                    # only a dependency's own parameters can reach the body parser.
                    non_body_default = (
                        isinstance(value, ast.Call)
                        and last_segment(value.func) in NON_BODY_DEFAULTS
                    )
                    if (
                        argument.annotation
                        and not non_body_default
                        and is_model(argument.annotation)
                    ) or dependency:
                        record(node, "FASTAPI-BODY", {"call": spelled(argument), "bounded": False})
        elif isinstance(node, ast.ClassDef):
            for base in node.bases:
                for origin in sorted(resolve(base)):
                    if origin.endswith("JSONDecoder") or origin in LOADER_CLASSES:
                        # A subclass reaches the parser through its own methods (super()).
                        record(
                            node,
                            f"class-base:{origin}",
                            {"call": f"class {node.name}({spelled(base)})", "bounded": False},
                        )
        elif isinstance(node, ast.Import):
            if any(item.name.split(".")[0] in REFUSED_ROOTS for item in node.names):
                record(node, UNKNOWN, {"call": spelled(node), "bounded": False})
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module.split(".")[0] in REFUSED_ROOTS or (
                any(item.name == "*" for item in node.names)
                and (module.split(".")[0] in PARSER_ROOTS or module.endswith("json_depth"))
            ):
                record(node, UNKNOWN, {"call": spelled(node), "bounded": False})
        elif isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load):
            parent = parents.get(node)
            if (isinstance(parent, ast.Attribute) and parent.value is node) or id(
                node
            ) in annotated:
                continue  # Only the outermost reference of a chain is judged.
            origins = resolve(node)
            if (
                any(tracked_origin(origin) for origin in origins)
                or (
                    has_parser_import
                    and any(
                        origin == name or origin.startswith(f"{name}.")
                        for origin in origins
                        for name in NAMESPACE_ATTRIBUTES
                    )
                )
            ) and not accounted(node, origins):
                record(node, UNKNOWN, {"call": spelled(node), "bounded": False})
    return rows

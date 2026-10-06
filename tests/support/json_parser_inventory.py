"""Capability-based JSON/YAML and framework-body inventory, independent of line numbers."""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path
from typing import Any

PARSER_METHODS = frozenset(
    {
        "raw_decode",
        "model_validate_json",
        "validate_json",
        "json",
        "receive_json",
        "api_route",
        "add_api_route",
        "add_api_websocket_route",
    }
)
BOUNDED = frozenset({"loads_bounded", "validate_json_bounded", "decode_string_token"})
BOUNDED_ORIGINS = frozenset(f"image_correction.json_depth.{name}" for name in BOUNDED)
UNKNOWN = "UNKNOWN-PARSER-CAPABILITY"
SDK_METHODS = (
    ".chat.completions.create",
    ".embeddings.create",
    ".images.edit",
    ".interactions.create",
)


def inventory(source: Path) -> list[dict[str, Any]]:
    trees = {path.name: ast.parse(path.read_text(encoding="utf-8")) for path in source.glob("*.py")}
    model_names = {"BaseModel", "RootModel"}
    while True:
        additions = {
            node.name
            for tree in trees.values()
            for node in ast.walk(tree)
            if isinstance(node, ast.ClassDef)
            and any(ast.unparse(base).split("[")[0] in model_names for base in node.bases)
        }
        additions |= {
            item.asname or item.name
            for tree in trees.values()
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
            for item in node.names
            if item.name in model_names
        }
        additions |= {
            target.id
            for tree in trees.values()
            for node in ast.walk(tree)
            if isinstance(node, ast.Assign)
            and isinstance(node.value, ast.Name)
            and node.value.id in model_names
            for target in node.targets
            if isinstance(target, ast.Name)
        }
        if additions <= model_names:
            break
        model_names |= additions
    rows: list[dict[str, Any]] = []
    for filename, tree in sorted(trees.items()):
        rows.extend(tree_inventory(filename, tree, model_names))
    return rows


def tree_inventory(filename: str, tree: ast.AST, model_names: set[str]) -> list[dict[str, Any]]:
    # Retain all possible origins on rebinding: lexical shadowing must never erase
    # a parser capability. Unsupported flows stay visible as UNKNOWN inventory rows.
    aliases: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                aliases.setdefault(item.asname or item.name.split(".")[0], set()).add(
                    item.name if item.asname else item.name.split(".")[0]
                )
        elif isinstance(node, ast.ImportFrom):
            for item in node.names:
                aliases.setdefault(item.asname or item.name, set()).add(
                    f"{node.module}.{item.name}"
                )

    def capability(origin: str) -> bool:
        method = origin.rsplit(".", 1)[-1]
        return (
            origin == UNKNOWN
            or origin in BOUNDED_ORIGINS
            or method in BOUNDED
            or method in PARSER_METHODS
            or origin in {"json.loads", "json.load", "pydantic_core.from_json"}
            or (origin.startswith(("orjson.", "ujson.", "yaml.")) and "load" in method)
            or ("JSONDecoder" in origin and method in {"decode", "raw_decode"})
            or any(origin.endswith(suffix) for suffix in SDK_METHODS)
        )

    def resolve(expression: ast.expr) -> set[str]:
        spelling = ast.unparse(expression)
        if spelling in aliases:
            return {UNKNOWN} if UNKNOWN in aliases[spelling] else aliases[spelling]
        if isinstance(expression, ast.Attribute):
            return {
                UNKNOWN if base == UNKNOWN else f"{base}.{expression.attr}"
                for base in resolve(expression.value)
            }
        if isinstance(expression, ast.Subscript) and carries_capability(expression.value):
            return {UNKNOWN}
        if isinstance(expression, ast.Call):
            functions = resolve(expression.func)
            if functions <= {"getattr", "builtins.getattr"} and len(expression.args) >= 2:
                attribute = expression.args[1]
                if isinstance(attribute, ast.Constant) and isinstance(attribute.value, str):
                    return {f"{base}.{attribute.value}" for base in resolve(expression.args[0])}
                # Dynamic attribute lookup on a parser namespace is never provably bounded.
                if any(
                    base in {"json", "orjson", "ujson", "yaml", "pydantic_core"}
                    or base.endswith("JSONDecoder")
                    or base.rsplit(".", 1)[-1] in model_names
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
        origins = resolve(expression)
        if any(
            capability(origin)
            or origin.endswith("JSONDecoder")
            or origin in {"json", "orjson", "ujson", "yaml", "pydantic_core"}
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
    # constructor annotations and callable factories until closure.
    assignment_count = sum(
        isinstance(node, (ast.Assign, ast.AnnAssign, ast.arg)) for node in ast.walk(tree)
    )
    for _iteration in range(assignment_count + 1):
        changed = False
        for node in ast.walk(tree):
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
            for target in targets:
                # Only parser-related origins matter. Ordinary assignments must
                # not produce a general expression expansion or cycles.
                tracked = {
                    name
                    for name in origins
                    if capability(name)
                    or name.endswith("JSONDecoder")
                    or name in {"json", "orjson", "ujson", "yaml", "pydantic_core"}
                }
                if (
                    isinstance(node, (ast.Assign, ast.AnnAssign))
                    and node.value is not None
                    and not tracked
                    and any(
                        capability(origin) for origin in aliases.get(ast.unparse(target), set())
                    )
                ):
                    tracked = {UNKNOWN}
                if (
                    tracked
                    and isinstance(node, (ast.Assign, ast.AnnAssign))
                    and node.value is not None
                    and any(
                        ast.unparse(child) == ast.unparse(target)
                        for child in ast.walk(node.value)
                        if isinstance(child, (ast.Name, ast.Attribute))
                    )
                ):
                    tracked = {UNKNOWN}
                prior = aliases.setdefault(ast.unparse(target), set()) if tracked else set()
                if not tracked <= prior:
                    prior |= tracked
                    changed = True
        if not changed:
            break
    else:
        # An alias cycle or unsupported expanding flow is a rejected capability,
        # not a reason to hang or omit the module from the closed gate.
        raise ValueError(f"unresolved parser capability cycle in {filename}")
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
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
        if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
            try:
                return is_model(ast.parse(annotation.value, mode="eval").body)
            except SyntaxError:
                return True  # An unresolvable body annotation cannot prove safety.
        if isinstance(annotation, ast.BinOp):
            return is_model(annotation.left) or is_model(annotation.right)
        if isinstance(annotation, ast.Subscript):
            if ast.unparse(annotation.value).rsplit(".", 1)[-1] == "Annotated":
                item = (
                    annotation.slice.elts[0]
                    if isinstance(annotation.slice, ast.Tuple)
                    else annotation.slice
                )
                return is_model(item)
            return is_model(annotation.value) or any(
                is_model(child)
                for child in ast.walk(annotation.slice)
                if isinstance(child, (ast.Name, ast.Attribute))
            )
        return any(
            origin.rsplit(".", 1)[-1] in model_names | {"dict", "list", "Dict", "List"}
            for origin in resolve(annotation)
        )

    functions = {
        node.name: node
        for node in ast.walk(tree)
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
            name = ast.unparse(endpoint)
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
        ast.unparse(argument.value)
        for call in ast.walk(tree)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr in {"add_api_route", "add_api_websocket_route"}
        for argument in call.keywords
        if argument.arg == "endpoint"
    }
    registrations |= {
        ast.unparse(call.args[1])
        for call in ast.walk(tree)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr in {"add_api_route", "add_api_websocket_route"}
        and len(call.args) >= 2
    }

    for node in sorted(
        ast.walk(tree),
        key=lambda value: (getattr(value, "lineno", 0), getattr(value, "col_offset", 0)),
    ):
        if (
            isinstance(node, ast.Return)
            and node.value is not None
            and carries_capability(node.value)
        ) or (
            isinstance(node, (ast.Assign, ast.AnnAssign))
            and node.value is not None
            and carries_capability(node.value)
            and any(
                not isinstance(target, (ast.Name, ast.Attribute))
                for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
            )
        ):
            record(node, UNKNOWN, {"call": ast.unparse(node), "bounded": False})
        elif isinstance(node, ast.Call):
            origins = resolve(node.func)
            parsers = sorted(origin for origin in origins if capability(origin))
            for origin in parsers:
                bounded = origins <= BOUNDED_ORIGINS
                parser = origin.rsplit(".", 1)[-1] if bounded else origin
                record(node, parser, {"call": ast.unparse(node), "bounded": bounded})
            if (
                not parsers
                and (
                    any(carries_capability(arg) for arg in node.args)
                    or any(carries_capability(keyword.value) for keyword in node.keywords)
                )
                and not origins <= {"getattr", "builtins.getattr", "functools.partial"}
            ):
                # Passing a parser to an arbitrary higher-order function is an
                # unproven capability escape even when its returned name is unused.
                record(node, UNKNOWN, {"call": ast.unparse(node), "bounded": False})
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if (filename, node.name) in {
                ("prompt_segments.py", "_json_pieces"),
                ("reviewed_ledger.py", "_json_tree"),
            }:
                guards = [
                    child
                    for child in ast.walk(node)
                    if isinstance(child, ast.Call)
                    and ast.unparse(child.func) == "require_json_depth"
                ]
                record(
                    node,
                    "CUSTOM-JSON",
                    {
                        "call": ast.unparse(guards[0]) if guards else node.name + "(raw)",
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
                    if (argument.annotation and is_model(argument.annotation)) or dependency:
                        record(
                            node, "FASTAPI-BODY", {"call": ast.unparse(argument), "bounded": False}
                        )
    return rows

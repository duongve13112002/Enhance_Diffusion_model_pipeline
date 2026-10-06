"""Capability-based JSON/YAML and framework-body inventory, independent of line numbers."""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path
from typing import Any

PARSER_METHODS = frozenset({"raw_decode", "model_validate_json", "validate_json", "json"})
BOUNDED = frozenset({"loads_bounded", "validate_json_bounded", "decode_string_token"})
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
        if additions <= model_names:
            break
        model_names |= additions
    rows: list[dict[str, Any]] = []
    for filename, tree in sorted(trees.items()):
        rows.extend(tree_inventory(filename, tree, model_names))
    return rows


def tree_inventory(filename: str, tree: ast.AST, model_names: set[str]) -> list[dict[str, Any]]:
    aliases: dict[str, str] = {}
    decoders: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            aliases.update({item.asname or item.name: item.name for item in node.names})
        elif isinstance(node, ast.ImportFrom):
            aliases.update(
                {item.asname or item.name: f"{node.module}.{item.name}" for item in node.names}
            )
        elif (
            isinstance(node, ast.Assign)
            and isinstance(node.value, ast.Call)
            and ast.unparse(node.value.func).endswith("JSONDecoder")
        ):
            decoders.update(ast.unparse(target) for target in node.targets)
        elif isinstance(node, ast.arg) and node.annotation:
            annotation = ast.unparse(node.annotation)
            if annotation.endswith("JSONDecoder"):
                decoders.add(node.arg)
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
        if isinstance(annotation, ast.Subscript):
            if ast.unparse(annotation.value).rsplit(".", 1)[-1] == "Annotated":
                item = (
                    annotation.slice.elts[0]
                    if isinstance(annotation.slice, ast.Tuple)
                    else annotation.slice
                )
                return is_model(item)
            return is_model(annotation.value)
        spelling = ast.unparse(annotation)
        resolved = aliases.get(spelling, spelling).rsplit(".", 1)[-1]
        return resolved in model_names

    for node in sorted(
        ast.walk(tree),
        key=lambda value: (getattr(value, "lineno", 0), getattr(value, "col_offset", 0)),
    ):
        if isinstance(node, ast.Call):
            spelling = ast.unparse(node.func)
            name = spelling.split(".")[0]
            resolved = aliases.get(name, name) + spelling[len(name) :]
            method = spelling.rsplit(".", 1)[-1]
            if method in BOUNDED:
                record(node, method, {"call": ast.unparse(node), "bounded": True})
            elif (
                method in PARSER_METHODS
                or (method == "decode" and spelling.rsplit(".", 1)[0] in decoders)
                or (resolved.startswith("yaml.") and "load" in method)
                or resolved in {"json.loads", "json.load", "pydantic_core.from_json"}
                or resolved.endswith("JSONDecoder.decode")
                or any(spelling.endswith(suffix) for suffix in SDK_METHODS)
                or ("JSONDecoder(" in spelling and method == "decode")
            ):
                record(node, resolved, {"call": ast.unparse(node), "bounded": False})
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
            route = any(
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Attribute)
                and decorator.func.attr in {"post", "put", "patch", "delete"}
                for decorator in node.decorator_list
            )
            if route:
                for argument in node.args.args:
                    if argument.annotation and is_model(argument.annotation):
                        record(
                            node, "FASTAPI-BODY", {"call": ast.unparse(argument), "bounded": False}
                        )
    return rows

"""AST scan for linguistic tables in application and operator modules.

Literal collections count from their first alphabetic entry, including single characters.
``maketrans`` is scanned in every scope. Other module/class assignments count word-like literals
and count alternations per branch. The registry distinguishes wire keys from linguistic rules.
A table is identified by its file and symbol name, never by a line or a source digest (decision
1230, D2), so an edit elsewhere in the file changes nothing here.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path

from tests.support.runtime_scan_scope import source_files

WORD = re.compile(r"[^\W\d_]+", re.UNICODE)


@dataclass(frozen=True)
class FoundTable:
    file: str
    name: str
    entries: int


def _entries(node: ast.AST) -> int:
    count = 0
    for child in ast.walk(node):
        if not (isinstance(child, ast.Constant) and isinstance(child.value, str)):
            continue
        text = child.value
        parts = text.split("|") if "|" in text else [text]
        for part in parts:
            stripped = part.strip()
            if WORD.fullmatch(stripped) or WORD.fullmatch(stripped.replace(" ", "")):
                count += 1
    return count


def scan_module(text: str, filename: str) -> list[FoundTable]:
    """Every table of one module; a name assigned twice in a scope is reported twice."""
    found: list[FoundTable] = []
    registered_translations: set[int] = set()
    tree = ast.parse(text, filename=filename)

    def collect(body: list[ast.stmt], scope: str = "", in_function: bool = False) -> None:
        for node in body:
            if isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
                collect(
                    node.body,
                    f"{scope}{node.name}.",
                    in_function or isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef),
                )
                continue
            if not isinstance(node, (ast.Assign, ast.AnnAssign)) or node.value is None:
                collect(
                    [child for child in ast.iter_child_nodes(node) if isinstance(child, ast.stmt)],
                    scope,
                    in_function,
                )
                continue
            entries = _entries(node.value)
            children = tuple(ast.walk(node.value))
            translation = any(
                isinstance(child, ast.Call)
                and isinstance(child.func, ast.Attribute)
                and child.func.attr == "maketrans"
                for child in children
            )
            if translation:
                registered_translations.update(
                    id(child)
                    for child in children
                    if isinstance(child, ast.Call)
                    and isinstance(child.func, ast.Attribute)
                    and child.func.attr == "maketrans"
                )
                entries = max(entries, 1)
            if not entries or (in_function and not translation):
                continue
            target = node.targets[0] if isinstance(node, ast.Assign) else node.target
            found.append(FoundTable(filename, scope + ast.unparse(target), entries))

    collect(tree.body)
    inline = 0
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "maketrans"
            and id(node) not in registered_translations
        ):
            inline += 1
            found.append(
                FoundTable(filename, f"<inline-maketrans-{inline}>", max(_entries(node), 1))
            )
    return found


def scan_language_tables(root: Path) -> list[FoundTable]:
    found: list[FoundTable] = []
    for path in source_files(root / "src"):
        found.extend(
            scan_module(path.read_text(encoding="utf-8"), path.relative_to(root).as_posix())
        )
    return found

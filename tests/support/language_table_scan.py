"""AST scan for linguistic tables in application and operator modules.

Literal collections count from their first alphabetic entry, including single characters.
``maketrans`` is scanned in every scope. Other module/class assignments count word-like literals
and count alternations per branch. The registry distinguishes wire keys from linguistic rules.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from tests.support.ast_bindings import Bindings, Refusal, project_reader, project_star_source
from tests.support.runtime_scan_scope import source_files

WORD = re.compile(r"[^\W\d_]+", re.UNICODE)


@dataclass(frozen=True)
class FoundTable:
    file: str
    name: str
    entries: int


@dataclass(frozen=True)
class TableOccurrence:
    table: FoundTable
    line: int
    statement: str
    # Owners of the names the statement reads, and the names no binding form defines.
    binding_evidence: tuple[str, ...] = ()
    unbound: tuple[str, ...] = ()
    refusals: tuple[Refusal, ...] = ()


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


def scan_occurrences(
    text: str, filename: str, read: Callable[[str], bytes | None] | None = None
) -> list[TableOccurrence]:
    """Keep the full statement for each hit, including repeated names in the same scope.

    A star import binds to ``read`` (project files by relative path); with no such file it is a
    hard error.
    """
    found: list[TableOccurrence] = []
    registered_translations: set[int] = set()
    tree = ast.parse(text, filename=filename)
    bindings = Bindings(tree, project_star_source(filename, read or (lambda _relative: None)))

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
            table = FoundTable(filename, scope + ast.unparse(target), entries)
            evidence, unbound, refusals = bindings.explain(node.value)
            found.append(
                TableOccurrence(table, node.lineno, ast.unparse(node), evidence, unbound, refusals)
            )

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
            table = FoundTable(filename, f"<inline-maketrans-{inline}>", max(_entries(node), 1))
            evidence, unbound, refusals = bindings.explain(node)
            found.append(
                TableOccurrence(table, node.lineno, ast.unparse(node), evidence, unbound, refusals)
            )
    return found


def scan_module(text: str, filename: str) -> list[FoundTable]:
    return [occurrence.table for occurrence in scan_occurrences(text, filename)]


def scan_language_occurrences(root: Path) -> list[TableOccurrence]:
    found: list[TableOccurrence] = []
    read = project_reader(root)
    for path in source_files(root / "src"):
        found.extend(
            scan_occurrences(
                path.read_text(encoding="utf-8"), path.relative_to(root).as_posix(), read
            )
        )
    return found


def scan_language_tables(root: Path) -> list[FoundTable]:
    return [occurrence.table for occurrence in scan_language_occurrences(root)]

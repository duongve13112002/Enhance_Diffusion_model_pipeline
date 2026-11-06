"""AST scan for natural-language word tables in ``src/image_correction`` (T-LANG-MODEL-FIRST).

A table is a module-level assignment whose value holds at least ``MIN_ENTRIES`` alphabetic string
entries (``a|b|c`` regex alternations count per branch; prose longer than 40 characters with spaces
is skipped). The scan is deliberately generous: it also finds identifier and schema-key sets, which
the registry classes as non-language, so a list cannot escape it by looking like one.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path

WORD = re.compile(r"[^\W\d_]{2,}", re.UNICODE)
MIN_ENTRIES = 8
PROSE_LENGTH = 40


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
        if len(text) > PROSE_LENGTH and " " in text.strip():
            continue
        parts = text.split("|") if "|" in text else [text]
        for part in parts:
            stripped = part.strip()
            if WORD.fullmatch(stripped) or WORD.fullmatch(stripped.replace(" ", "")):
                count += 1
    return count


def scan_language_tables(root: Path) -> list[FoundTable]:
    found: list[FoundTable] = []
    for path in sorted((root / "src" / "image_correction").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if not isinstance(node, (ast.Assign, ast.AnnAssign)) or node.value is None:
                continue
            entries = _entries(node.value)
            if entries < MIN_ENTRIES:
                continue
            target = node.targets[0] if isinstance(node, ast.Assign) else node.target
            found.append(
                FoundTable(path.relative_to(root).as_posix(), getattr(target, "id", "?"), entries)
            )
    return found

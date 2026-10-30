"""AST inventory of literal grant/permission tables in the runtime source.

T-AUDIT-GATES G3; S23, decisions 315, 457.

A *grant table* is a literal that bakes a user or deployment choice into logic, the shape that
let ``LEGACY_ARM_GRANTS`` keep per-window spend grants in ``src/`` after the grant became a
profile value. Three kinds are found, purely syntactically:

* ``decision-table``: a ``dict`` literal anywhere (a function that builds one at import counts)
  with a string key that names a decision or window id (``412``, ``decision-439``,
  ``window 451``).
* ``decision-set``: a ``set``/``tuple``/``list`` literal of two or more such ids (an allowlist),
  or the literal a comprehension iterates when it holds even one.
* ``decision-pairs``: a ``tuple``/``list`` of pairs whose first element is such an id, the shape
  ``dict(...)`` and ``MappingProxyType`` accept (``(("412", grants), ("429", grants))``).
* ``name-table``: a ``dict`` literal at module or class level (a table, not a record built in a
  function) with a string key that names a provider or model (``claude-api``, ``gemini``,
  ``flux2-klein-9b``).

The key patterns are data in ``tests/support/literal_table_inventory.json`` (``decision_key``,
``name_key``). A row is identified by file, enclosing scope, kind, the matching keys and the ordinal
among identical rows, never by a line number. ``tests/unit/test_src_no_literal_tables.py`` compares
the scan with the reviewed rows; a function-local record dict, a comprehension and ``dict(a=1)`` are
not tables and are not scanned (limit of the heuristic: a table built from non-literal keys is
invisible).
"""

from __future__ import annotations

import ast
import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

INVENTORY_PATH = Path(__file__).with_name("literal_table_inventory.json")
SCHEMA = "literal-table-inventory/1"
# Allowed classes and, per class, the actions a row may carry; ``defect-pending`` is the only class
# that names an owner (the task that deletes the table) and is capped by ``defect_pending_ceiling``.
ACTIONS = {
    "adapter-wiring": ("keep",),
    "protocol-bound": ("keep",),
    "artifact-bound": ("keep",),
    "defect-pending": ("remove",),
}
ROW_FIELDS = ("key", "class", "action", "owner", "reason")
MIN_REASON_LENGTH = 60
KIND_DECISION_TABLE = "decision-table"
KIND_DECISION_SET = "decision-set"
KIND_DECISION_PAIRS = "decision-pairs"
KIND_NAME_TABLE = "name-table"
KEY_PREVIEW = 80
DECISION_SET_MIN = 2


@dataclass(frozen=True)
class Table:
    """One literal table found in the source."""

    key: str
    file: str
    scope: str
    kind: str
    keys: str


def load(path: Path = INVENTORY_PATH) -> dict[str, Any]:
    """The reviewed inventory document."""

    document = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def source_files(source: Path) -> list[Path]:
    """Every runtime module under ``source / image_correction``, in a stable order."""

    package = source / "image_correction"
    return sorted(path for path in package.rglob("*.py") if "__pycache__" not in path.parts)


def _strings(nodes: Iterable[ast.expr | None]) -> list[str]:
    """String constants of ``nodes``; an integer key is not an id (HTTP codes, code points)."""

    return [n.value for n in nodes if isinstance(n, ast.Constant) and isinstance(n.value, str)]


class _Collector:
    def __init__(self, decision_key: re.Pattern[str], name_key: re.Pattern[str]) -> None:
        self.decision_key = decision_key
        self.name_key = name_key
        self.rows: list[tuple[str, str, str]] = []
        self.claimed: set[int] = set()

    def walk(self, node: ast.AST, scopes: tuple[str, ...], in_function: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                self.walk(child, (*scopes, child.name), True)
                continue
            if isinstance(child, ast.ClassDef):
                self.walk(child, (*scopes, child.name), in_function)
                continue
            if isinstance(child, ast.Dict):
                self._dict(child, scopes, in_function)
            elif isinstance(child, ast.Set | ast.Tuple | ast.List):
                self._sequence(child, scopes)
            elif isinstance(child, ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp):
                self._comprehension(child, scopes)
            self.walk(child, scopes, in_function)

    def _comprehension(
        self,
        node: ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp,
        scopes: tuple[str, ...],
    ) -> None:
        """A comprehension over a literal of decision ids builds a table from as few as one id."""

        for generator in node.generators:
            source = generator.iter
            if not isinstance(source, ast.Set | ast.Tuple | ast.List):
                continue
            ids = [k for k in _strings(source.elts) if self.decision_key.fullmatch(k)]
            if ids:
                self.claimed.add(id(source))
                self.rows.append((".".join(scopes), KIND_DECISION_SET, ",".join(ids)[:KEY_PREVIEW]))

    def _dict(self, node: ast.Dict, scopes: tuple[str, ...], in_function: bool) -> None:
        keys = _strings(node.keys)
        scope = ".".join(scopes)
        decisions = [k for k in keys if self.decision_key.fullmatch(k)]
        if decisions:
            self.rows.append((scope, KIND_DECISION_TABLE, ",".join(decisions)[:KEY_PREVIEW]))
            return
        names = [k for k in keys if self.name_key.fullmatch(k)]
        if names and not in_function:
            self.rows.append((scope, KIND_NAME_TABLE, ",".join(names)[:KEY_PREVIEW]))

    def _sequence(self, node: ast.Set | ast.Tuple | ast.List, scopes: tuple[str, ...]) -> None:
        if id(node) in self.claimed:
            return
        scope = ".".join(scopes)
        ids = [k for k in _strings(node.elts) if self.decision_key.fullmatch(k)]
        if len(ids) >= DECISION_SET_MIN:
            self.rows.append((scope, KIND_DECISION_SET, ",".join(ids)[:KEY_PREVIEW]))
        # A table written as pairs, ``(("412", grants), ("429", grants))``, feeds ``dict(...)``.
        pairs = [
            first
            for pair in node.elts
            if isinstance(pair, ast.Tuple | ast.List) and pair.elts
            for first in _strings(pair.elts[:1])
            if self.decision_key.fullmatch(first)
        ]
        if pairs:
            self.rows.append((scope, KIND_DECISION_PAIRS, ",".join(pairs)[:KEY_PREVIEW]))


def scan_modules(
    modules: Iterable[tuple[str, str]], *, decision_key: str, name_key: str
) -> list[Table]:
    """Tables of ``(relative path, source text)`` pairs, keyed and ordered deterministically."""

    collector_args = (re.compile(decision_key), re.compile(name_key, re.IGNORECASE))
    tables: list[Table] = []
    seen: Counter[str] = Counter()
    for relative, text in modules:
        collector = _Collector(*collector_args)
        collector.walk(ast.parse(text, filename=relative), (), False)
        for scope, kind, keys in collector.rows:
            base = f"{relative}::{scope or '<module>'}::{kind}::{keys}"
            seen[base] += 1
            key = base if seen[base] == 1 else f"{base}#{seen[base]}"
            tables.append(Table(key, relative, scope or "<module>", kind, keys))
    return tables


def scan(source: Path, patterns: Mapping[str, str]) -> list[Table]:
    """Every literal table of the runtime source under ``source``."""

    return scan_modules(
        (
            (path.relative_to(source).as_posix(), path.read_text(encoding="utf-8"))
            for path in source_files(source)
        ),
        decision_key=patterns["decision_key"],
        name_key=patterns["name_key"],
    )


def compare(
    found: Sequence[Table], rows: Sequence[Mapping[str, object]]
) -> tuple[list[str], list[str]]:
    """The keys found without a reviewed row, and the reviewed rows without a table (stale)."""

    reviewed = {str(row["key"]) for row in rows}
    present = {table.key for table in found}
    return (
        sorted(present - reviewed),
        sorted(reviewed - present),
    )

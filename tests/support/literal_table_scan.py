"""Syntactic candidates across runtime, operator, test, tool and configuration areas.

Single decision/name/ordinary string collections, literal mappings, regex API calls and complete
JSON/YAML documents require content-bound review. A code table is bound to its own statement
(``statement_digest``: the table plus the statement that holds it, without positions), so a row
survives edits elsewhere in the file and moves with its statement, while a changed statement needs
a new review. A whole data or format document is its own statement and is bound whole.
The scanner inventories syntax; it cannot prove semantic compliance or independent review.
Nonliteral dynamic tables still need the manual class sweep required by R-261.

Decision 660: only decision-id and provider/model tables under ``image_correction/``
(``gate_scope``) block; the wide scan is a report (``report``,
``python -m tests.support.literal_table_scan``).
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tests.support.runtime_scan_scope import data_files, other_files, relative_name, source_files

INVENTORY_PATH = Path(__file__).with_name("literal_table_inventory.json")
SCHEMA = "literal-table-inventory/1"
# Allowed classes and, per class, the actions a row may carry; ``defect-pending`` is the only class
# that names an owner (the task that deletes the table) and is capped by ``defect_pending_ceiling``.
ACTIONS = {
    "adapter-wiring": ("keep",),
    "protocol-bound": ("keep",),
    "artifact-bound": ("keep",),
    "safety-bound": ("keep",),
    "defect-pending": ("remove",),
}
ROW_FIELDS = ("key", "class", "action", "owner", "reason", "source_sha256")
MIN_REASON_LENGTH = 60
KIND_DECISION_TABLE = "decision-table"
KIND_DECISION_SET = "decision-set"
KIND_DECISION_PAIRS = "decision-pairs"
KIND_NAME_TABLE = "name-table"
KIND_NAME_SET = "name-set"
KIND_STRING_TABLE = "string-table"
KIND_STRING_SET = "string-set"
KIND_REGEX = "regex-pattern"
KEY_PREVIEW = 80
# Decision 660: the blocking gate covers decision-id and provider/model tables in runtime code
# (``src/image_correction``); every other candidate is a non-blocking report (``report``).
GATE_KINDS = frozenset(
    {
        KIND_DECISION_TABLE,
        KIND_DECISION_SET,
        KIND_DECISION_PAIRS,
        KIND_NAME_TABLE,
        KIND_NAME_SET,
    }
)
GATE_AREA = "image_correction/"
REPORT_SCHEMA = "literal-table-report/1"


@dataclass(frozen=True)
class Table:
    """One literal table found in the source."""

    key: str
    file: str
    scope: str
    kind: str
    keys: str
    line: int = 0
    source_sha256: str = ""


def load(path: Path = INVENTORY_PATH) -> dict[str, Any]:
    """The reviewed inventory document."""

    document = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_pairs)
    assert isinstance(document, dict)
    return document


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_inventory_key")
        result[key] = value
    return result


def _strings(nodes: Iterable[ast.expr | None]) -> list[str]:
    """String constants of ``nodes``; an integer key is not an id (HTTP codes, code points)."""

    return [n.value for n in nodes if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def statement_digest(table: ast.AST, statement: ast.AST | None) -> str:
    """Digest of one table and the statement that holds it, never of the file or a line.

    Position attributes stay out of ``ast.dump``, so an edit elsewhere in the file moves nothing.
    A simple statement is bound whole (its target name and operators included); a compound one
    (``if``, ``for``, ``def``) is bound by its header, without the nested statement bodies, which
    their own tables bind. A changed table or a changed holding statement changes the digest.
    """

    parts = [ast.dump(table)]
    if statement is not None:
        parts.append(type(statement).__name__)
        for name in statement._fields:
            value = getattr(statement, name, None)
            items = value if isinstance(value, list) else [value]
            for item in items:
                if isinstance(item, ast.stmt | ast.excepthandler | ast.match_case):
                    continue  # a nested body binds through its own tables
                parts.append(f"{name}={ast.dump(item) if isinstance(item, ast.AST) else item!r}")
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()


class _Collector:
    def __init__(self, decision_key: re.Pattern[str], name_key: re.Pattern[str]) -> None:
        self.decision_key = decision_key
        self.name_key = name_key
        self.rows: list[tuple[str, str, str, int, str]] = []
        self.claimed: set[int] = set()
        self.regex_modules = {"re"}
        self.regex_functions: set[str] = set()
        self.statement: ast.stmt | None = None

    def add(self, scope: str, kind: str, keys: str, node: ast.AST) -> None:
        line = getattr(node, "lineno", 1)
        self.rows.append((scope, kind, keys, line, statement_digest(node, self.statement)))

    def walk(self, node: ast.AST, scopes: tuple[str, ...], in_function: bool) -> None:
        outer = self.statement
        if isinstance(node, ast.stmt):
            self.statement = node
        try:
            self._walk(node, scopes, in_function)
        finally:
            self.statement = outer

    def _walk(self, node: ast.AST, scopes: tuple[str, ...], in_function: bool) -> None:
        if isinstance(node, ast.Module):
            for imported in ast.walk(node):
                if isinstance(imported, ast.Import):
                    self.regex_modules.update(
                        alias.asname or alias.name for alias in imported.names if alias.name == "re"
                    )
                elif isinstance(imported, ast.ImportFrom) and imported.module == "re":
                    self.regex_functions.update(
                        alias.asname or alias.name for alias in imported.names
                    )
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
            elif (
                isinstance(child, ast.Call)
                and (
                    (
                        isinstance(child.func, ast.Attribute)
                        and isinstance(child.func.value, ast.Name)
                        and child.func.value.id in self.regex_modules
                    )
                    or (isinstance(child.func, ast.Name) and child.func.id in self.regex_functions)
                )
                and (child.args or any(k.arg == "pattern" for k in child.keywords))
            ):
                pattern = (
                    child.args[0]
                    if child.args
                    else next(k.value for k in child.keywords if k.arg == "pattern")
                )
                self.add(".".join(scopes), KIND_REGEX, ast.unparse(pattern)[:KEY_PREVIEW], child)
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
                self.add(".".join(scopes), KIND_DECISION_SET, ",".join(ids)[:KEY_PREVIEW], source)

    def _dict(self, node: ast.Dict, scopes: tuple[str, ...], in_function: bool) -> None:
        keys = _strings(node.keys)
        scope = ".".join(scopes)
        decisions = [k for k in keys if self.decision_key.fullmatch(k)]
        if decisions:
            self.add(scope, KIND_DECISION_TABLE, ",".join(decisions)[:KEY_PREVIEW], node)
            return
        names = [k for k in keys if self.name_key.fullmatch(k)]
        if names and not in_function:
            self.add(scope, KIND_NAME_TABLE, ",".join(names)[:KEY_PREVIEW], node)
        elif keys and (
            not in_function
            or all(
                isinstance(value, ast.Constant | ast.List | ast.Tuple | ast.Set | ast.Dict)
                for value in node.values
            )
        ):
            self.add(scope, KIND_STRING_TABLE, ",".join(keys)[:KEY_PREVIEW], node)

    def _sequence(self, node: ast.Set | ast.Tuple | ast.List, scopes: tuple[str, ...]) -> None:
        if id(node) in self.claimed:
            return
        scope = ".".join(scopes)
        ids = [k for k in _strings(node.elts) if self.decision_key.fullmatch(k)]
        if ids:
            self.add(scope, KIND_DECISION_SET, ",".join(ids)[:KEY_PREVIEW], node)
        else:
            values = _strings(node.elts)
            names = [value for value in values if self.name_key.fullmatch(value)]
            if names:
                self.add(scope, KIND_NAME_SET, ",".join(names)[:KEY_PREVIEW], node)
            elif values:
                self.add(scope, KIND_STRING_SET, ",".join(values)[:KEY_PREVIEW], node)
        # A table written as pairs, ``(("412", grants), ("429", grants))``, feeds ``dict(...)``.
        pairs = [
            first
            for pair in node.elts
            if isinstance(pair, ast.Tuple | ast.List) and pair.elts
            for first in _strings(pair.elts[:1])
            if self.decision_key.fullmatch(first)
        ]
        if pairs:
            self.add(scope, KIND_DECISION_PAIRS, ",".join(pairs)[:KEY_PREVIEW], node)


def scan_modules(
    modules: Iterable[tuple[str, str]], *, decision_key: str, name_key: str
) -> list[Table]:
    """Tables of ``(relative path, source text)`` pairs, keyed and ordered deterministically."""

    collector_args = (re.compile(decision_key), re.compile(name_key, re.IGNORECASE))
    tables: list[Table] = []
    seen: Counter[str] = Counter()
    for relative, text in modules:
        collector = _Collector(*collector_args)
        try:
            tree = ast.parse(text, filename=relative)
        except SyntaxError as error:
            tables.append(
                Table(
                    f"{relative}::<module>::source-parse-error",
                    relative,
                    "<module>",
                    "source-parse-error",
                    "",
                    error.lineno or 1,
                )
            )
            continue
        collector.walk(tree, (), False)
        for scope, kind, keys, line, digest in collector.rows:
            base = f"{relative}::{scope or '<module>'}::{kind}::{keys}"
            seen[base] += 1
            key = base if seen[base] == 1 else f"{base}#{seen[base]}"
            tables.append(
                Table(
                    key,
                    relative,
                    scope or "<module>",
                    kind,
                    keys,
                    line,
                    digest,
                )
            )
    return tables


def scan(source: Path, patterns: Mapping[str, str]) -> list[Table]:
    """Every literal table of the runtime source under ``source``."""

    found = scan_modules(
        (
            (relative_name(path, source), path.read_text(encoding="utf-8"))
            for path in source_files(source)
        ),
        decision_key=patterns["decision_key"],
        name_key=patterns["name_key"],
    )
    for path in data_files(source):
        found.extend(scan_data(relative_name(path, source), path.read_text(encoding="utf-8")))
    for path in other_files(source):
        relative = relative_name(path, source)
        found.append(
            Table(
                f"{relative}::<document>::format-review",
                relative,
                "<document>",
                "format-review",
                path.suffix,
                1,
                hashlib.sha256(path.read_bytes()).hexdigest(),
            )
        )
    return found


def scan_data(filename: str, text: str) -> list[Table]:
    """Inventory every data collection, retaining duplicate keys/aliases as syntax nodes."""
    import yaml

    rows: list[Table] = []
    digest_text = text
    try:
        document_value = json.loads(text, object_pairs_hook=_unique_pairs)
        if (
            isinstance(document_value, dict)
            and document_value.get("schema") == SCHEMA
            and set(document_value)
            == {"schema", "purpose", "patterns", "defect_pending_ceiling", "rows"}
            and isinstance(document_value["rows"], list)
            and all(
                isinstance(row, dict) and set(row) <= set(ROW_FIELDS)
                for row in document_value["rows"]
            )
        ):
            # The review-registry wire format excludes only its binding metadata from its
            # digest, avoiding a self-hash cycle. Policy, classification and reasons are bound.
            document_value["rows"] = [
                {key: value for key, value in row.items() if key != "source_sha256"}
                for row in document_value["rows"]
            ]
            digest_text = json.dumps(
                document_value, sort_keys=True, ensure_ascii=True, allow_nan=False
            )
    except (ValueError, RecursionError):
        pass
    digest = hashlib.sha256(digest_text.encode()).hexdigest()
    try:
        documents = list(yaml.compose_all(text, Loader=yaml.SafeLoader))
    except (yaml.YAMLError, RecursionError):
        return [
            Table(
                f"{filename}::<document>::data-parse-error",
                filename,
                "<document>",
                "data-parse-error",
                "",
                1,
            )
        ]

    def visit(node, scope: str, ancestors: frozenset[int]) -> None:
        if id(node) in ancestors:
            rows.append(
                Table(
                    f"{filename}::{scope}::data-cycle",
                    filename,
                    scope,
                    "data-cycle",
                    "",
                    node.start_mark.line + 1,
                )
            )
            return
        ancestors = ancestors | {id(node)}
        if isinstance(node, yaml.MappingNode | yaml.SequenceNode):
            kind = "data-table" if isinstance(node, yaml.MappingNode) else "data-set"
            keys = (
                ",".join(str(key.value) for key, _ in node.value)[:KEY_PREVIEW]
                if isinstance(node, yaml.MappingNode)
                else str(len(node.value))
            )
            # One review unit per complete data document avoids a registry requiring another
            # classification row for each row it adds to itself. Nested structure is still
            # traversed for cycles; the review covers the complete document, not its label.
            if scope.startswith("document-") and "/" not in scope:
                rows.append(
                    Table(
                        f"{filename}::{scope}::{kind}",
                        filename,
                        scope,
                        kind,
                        keys,
                        node.start_mark.line + 1,
                        digest,
                    )
                )
            children = (
                [(f"{scope}/{index}", value) for index, value in enumerate(node.value)]
                if isinstance(node, yaml.SequenceNode)
                else [
                    (f"{scope}/{index}:{key.value}", value)
                    for index, (key, value) in enumerate(node.value)
                ]
            )
            for child_scope, child in children:
                visit(child, child_scope, ancestors)

    for index, document in enumerate(documents):
        if document is not None:
            visit(document, f"document-{index}", frozenset())
    return rows


def gate_scope(found: Iterable[Table]) -> list[Table]:
    """The tables the blocking gate covers: decision/name kinds in runtime code."""

    return [t for t in found if t.kind in GATE_KINDS and t.file.startswith(GATE_AREA)]


def report(found: Sequence[Table]) -> dict[str, Any]:
    """Counts of every candidate by kind and area; informational, it never fails."""

    in_gate = {id(table) for table in gate_scope(found)}
    return {
        "schema": REPORT_SCHEMA,
        "candidates": len(found),
        "files": len({table.file for table in found}),
        "gate_scope": len(in_gate),
        "outside_gate": len(found) - len(in_gate),
        "by_kind": dict(sorted(Counter(table.kind for table in found).items())),
        "by_area": dict(sorted(Counter(table.file.split("/")[0] for table in found).items())),
    }


def write_report(summary: Mapping[str, Any], out: Path, root: Path) -> Path:
    """Write ``summary`` as JSON to ``out``, which must resolve inside ``root``."""

    resolved = out.resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ValueError(f"report path is outside the project root: {out}")
    resolved.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return resolved


def main(argv: Sequence[str] | None = None) -> int:
    """Print the wide-scan report; ``--out`` also writes it as JSON inside the project root."""

    import argparse

    from tests.support.source_root import source_root

    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("--out", type=Path, default=None, help="JSON path inside the project root")
    args = parser.parse_args(argv)
    source = source_root()
    summary = report(scan(source, load()["patterns"]))
    if args.out is not None:
        try:
            write_report(summary, args.out, source.parent)
        except ValueError as error:
            parser.error(str(error))
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


def compare(
    found: Sequence[Table], rows: Sequence[Mapping[str, object]]
) -> tuple[list[str], list[str]]:
    """The keys found without a reviewed row, and the reviewed rows without a table (stale)."""

    current = {table.key: table for table in found}
    listed = {str(row["key"]) for row in rows}
    reviewed = {
        str(row["key"])
        for row in rows
        if str(row["key"]) in current
        and len(current[str(row["key"])].source_sha256) == 64
        and row.get("source_sha256") == current[str(row["key"])].source_sha256
        and current[str(row["key"])].kind
        not in {"source-parse-error", "data-parse-error", "data-cycle"}
    }
    present = {table.key for table in found}
    return (
        sorted(present - reviewed),
        sorted(listed - reviewed),
    )


if __name__ == "__main__":
    raise SystemExit(main())

"""Lint for the `applied:` marker of `tasks/DECISIONS_INDEX.md` rows (decision 353, WP-15).

A decision row from `applied_from_decision` on (`memory_hooks.json`) carries, at the end of a cell, either
`applied: <path>[, <path>...]` (the files that implement it) or `applied: pending` (decided, not yet applied).
`check` prints rows without a valid marker and the `pending` ids, and exits 1 when a marker is missing or malformed
(`pending` is valid). The session-start hook imports `scan` to list pending rows. The index file is PM-owned: this tool
only reads it. Standard library only (runs with `python -B -I`).

Usage: decisions_applied.py check [--index PATH] [--config PATH]
"""

from __future__ import annotations

import argparse
import importlib.util
import re
import sys
from pathlib import Path
from typing import Any, NamedTuple

ROOT = Path(__file__).resolve().parents[2]
INDEX = ROOT / "tasks" / "DECISIONS_INDEX.md"
CONFIG_MODULE = Path(__file__).resolve().parent / "memory_hooks_config.py"
ROW = re.compile(r"^\|\s*(\d+)([a-z]?)\s*\|\s*(\d{4}-\d{2}-\d{2})\s*\|(.*)$")
# The marker value runs to the end of its cell (the next `|`) or of the line.
MARKER = re.compile(r"(?:^|[\s(*_])applied:[ \t]*([^|\n]*?)[ \t]*(?:\||$)", re.IGNORECASE)
PATH_ITEM = re.compile(r"[^\s,;|()]+")  # no parentheses: "(applied: x.py)" is a malformed marker


class Row(NamedTuple):
    """NamedTuple, not a dataclass: hooks load this file by path, where dataclasses cannot find the module."""

    ident: str
    state: str  # applied | pending | missing | malformed
    files: tuple[str, ...]
    line: int


def parse_marker(cell_text: str) -> tuple[str, tuple[str, ...]]:
    """(state, files) of the last `applied:` marker in the text of a row."""
    matches = list(MARKER.finditer(cell_text))
    if not matches:
        return "missing", ()
    value = matches[-1].group(1).strip()
    items = [part.strip().strip("`").strip() for part in re.split(r"[,;]", value)]
    if not value or not all(items):
        return "malformed", ()
    if len(items) == 1 and items[0].lower() == "pending":
        return "pending", ()
    if any(item.lower() == "pending" for item in items) or not all(
        PATH_ITEM.fullmatch(item) for item in items
    ):
        return "malformed", ()
    return "applied", tuple(items)


def scan(text: str, from_decision: int) -> list[Row]:
    """One `Row` per decision row whose number is at least `from_decision`, in file order."""
    rows: list[Row] = []
    for number, line in enumerate(text.split("\n"), start=1):
        match = ROW.match(line.strip())
        if not match or int(match[1]) < from_decision:
            continue
        state, files = parse_marker(match[4])
        rows.append(Row(f"{match[1]}{match[2]}", state, files, number))
    return rows


def load_settings(config: Path | None = None) -> Any:
    spec = importlib.util.spec_from_file_location("memory_hooks_config", CONFIG_MODULE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.load(config) if config else module.load()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="report rows without a valid applied marker")
    check.add_argument("--index", type=Path, default=INDEX)
    check.add_argument("--config", type=Path, default=None)
    args = parser.parse_args(argv)
    settings = load_settings(args.config)
    try:
        from_decision = settings.int_("applied_from_decision")
    except Exception as exc:  # NotConfigured, from a module loaded by path (class identity differs)
        print(f"decisions_applied: {exc}", file=sys.stderr)
        return 2
    try:
        text = args.index.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as exc:
        print(f"decisions_applied: cannot read {args.index}: {type(exc).__name__}", file=sys.stderr)
        return 2
    rows = scan(text, from_decision)
    bad = [row for row in rows if row.state in ("missing", "malformed")]
    pending = [row.ident for row in rows if row.state == "pending"]
    for row in bad:
        print(f"{args.index.name}:{row.line} decision {row.ident}: {row.state} `applied:` marker")
    print(
        f"rows from {from_decision}: {len(rows)}; applied {sum(r.state == 'applied' for r in rows)}; "
        f"pending {len(pending)}"
        + (f" ({', '.join(pending)})" if pending else "")
        + f"; bad {len(bad)}"
    )
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

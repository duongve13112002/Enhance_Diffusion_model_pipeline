"""Reviewed classification of the other numeric bounds and defaults (R3-CONFIG-CLEANUP, A4).

``tests/support/bound_scope_inventory.json`` holds one row per bound found by ``bound_scan``
(``lt=`` in the runtime source, ``le=``/``lt=`` in ``scripts/``, numeric ``Field(default=N)``);
``tasks/R3_CONFIG_CLEANUP_BOUND_SCOPE.md`` is the table rendered from that original A4 inventory.
The supplementary review covers the later scanner expansion and stores a source witness per row.
Classes follow CLAUDE.md section 5 and are shared with ``le_cap_inventory``.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from tests.support.le_cap_inventory import CLASSES

REPOSITORY = Path(__file__).resolve().parents[2]
INVENTORY_PATH = REPOSITORY / "tests" / "support" / "bound_scope_inventory.json"
REVIEW_PATH = REPOSITORY / "tests" / "fixtures" / "bound_scope_review.json"
MARKDOWN_PATH = REPOSITORY / "tasks" / "R3_CONFIG_CLEANUP_BOUND_SCOPE.md"
SCHEMA = "bound-scope-inventory-v1"
MIN_REASON_LENGTH = 40
ROW_FIELDS = ("key", "class", "reason")


def load(path: Path = INVENTORY_PATH) -> dict[str, Any]:
    document = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def counts_by_class(rows: list[dict[str, Any]]) -> dict[str, int]:
    counted = Counter(row["class"] for row in rows)
    return {name: counted[name] for name in CLASSES if counted[name]}


def counts_by_kind(rows: list[dict[str, Any]]) -> dict[str, int]:
    return dict(Counter(row["key"].split("::", 1)[0] for row in rows))


def render_markdown(document: dict[str, Any]) -> str:
    """The committed table, byte for byte; the ratchet test compares it with the file."""

    rows: list[dict[str, Any]] = document["rows"]
    reasons: dict[str, str] = document["reasons"]
    kinds = counts_by_kind(rows)
    lines = [
        "# R3-CONFIG-CLEANUP: inventory of the other numeric bounds and defaults (A4; "
        "decisions 315, 457)",
        "",
        "Generated from `tests/support/bound_scope_inventory.json` (the reviewed source of truth) "
        "by `tests/support/bound_scope_inventory.py`; `tests/unit/test_bound_scope_ratchet.py` "
        "fails when this table, the JSON and the scan (`tests/support/bound_scan.py`) disagree. "
        "Edit the JSON, then regenerate this file; never edit the table by hand. The `le=` caps "
        "of `src/image_correction` are in `R3_CONFIG_CLEANUP_LE_INVENTORY.md`.",
        "",
        f"Total: **{len(rows)}** rows. Kinds: "
        + ", ".join(f"{k} {v}" for k, v in kinds.items())
        + ". Classes: "
        + ", ".join(f"{k} {v}" for k, v in counts_by_class(rows).items())
        + ".",
        "",
        "Kinds: `src-lt` is an `lt=` in `src/image_correction`; `scripts-cap` an `le=`/`lt=` in "
        "`scripts/`; `default-number` a numeric `Field(default=N)` (a hidden default of a "
        "validated model). Every other bound or default of these kinds was dropped or moved to "
        "the profile in A4.",
        "",
        "## Rows",
        "",
        "| # | Kind | File | Scope | Field | Bound | Class | Reason |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for number, row in enumerate(rows, start=1):
        kind, file, scope, field, bound = row["key"].split("::", 4)
        cells = [
            str(number),
            kind,
            f"`{file.removeprefix('image_correction/')}`",
            f"`{scope}`",
            f"`{field}`",
            f"`{bound}`",
            row["class"],
            reasons[row["reason"]],
        ]
        lines.append("| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |")
    lines += [
        "",
        "## Sample opened in full (class-by-class verification)",
        "",
        "Every row of these kinds was classified from its declaration; the declarations below "
        "were additionally opened with their callers and tests to confirm the reason:",
        "",
    ]
    lines += [f"- `{name}`" for name in document["sampled_opened"]]
    return "\n".join(lines) + "\n"

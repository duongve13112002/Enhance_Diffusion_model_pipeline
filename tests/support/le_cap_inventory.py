"""Reviewed classification of every ``le=`` cap (R3-CONFIG-CLEANUP, decisions 315 and 457).

``tests/support/le_cap_inventory.json`` holds one row per cap found by ``le_cap_scan``;
``tasks/R3_CONFIG_CLEANUP_LE_INVENTORY.md`` is the table rendered from it. Classes follow
CLAUDE.md section 5; the action says what attempts A3/A4 do with the row.

The evidence records that a reason names (``R3_T93_RATCHET_EVIDENCE_*.md``) are in
``tasks/archive/closed-20261231/``; a cited line does not count the two banner lines at the top.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

REPOSITORY = Path(__file__).resolve().parents[2]
INVENTORY_PATH = REPOSITORY / "tests" / "support" / "le_cap_inventory.json"
MARKDOWN_PATH = REPOSITORY / "tasks" / "R3_CONFIG_CLEANUP_LE_INVENTORY.md"
FORWARDING_PATH = REPOSITORY / "tests" / "fixtures" / "le_cap_forwarding.json"
SCHEMA = "le-cap-inventory-v1"

CLASSES = (
    "configurable",
    "protocol-bound",
    "artifact-bound",
    "safety-bound",
    "test-only",
    "defect",
)
# Class -> the actions A3/A4 may take. ``drop-with-setting`` is an evidence field that mirrors a
# configurable value: it is dropped or raised in the same change as that setting.
ACTIONS = {
    "configurable": ("drop", "drop-with-setting"),
    "protocol-bound": ("keep",),
    "artifact-bound": ("keep",),
    "safety-bound": ("keep",),
    "test-only": ("keep",),
    "defect": ("decide",),
}
MIN_REASON_LENGTH = 20
ROW_FIELDS = ("key", "file", "scope", "field", "value", "bounds", "class", "reason", "action")


def load(path: Path = INVENTORY_PATH) -> dict[str, Any]:
    document = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def counts_by_class(rows: list[dict[str, Any]]) -> dict[str, int]:
    counted = Counter(row["class"] for row in rows)
    return {name: counted[name] for name in CLASSES if counted[name]}


def render_markdown(document: dict[str, Any]) -> str:
    """The committed table, byte for byte; the ratchet test compares it with the file."""

    rows: list[dict[str, Any]] = document["rows"]
    lines = [
        "# R3-CONFIG-CLEANUP: inventory of the `le=` caps (A0; decisions 315, 457)",
        "",
        "Generated from `tests/support/le_cap_inventory.json` (the reviewed source of truth) by "
        "`tests/support/le_cap_inventory.py`; `tests/unit/test_le_cap_ratchet.py` fails when "
        "this table, the JSON and the scan of `src/image_correction` disagree. Edit the JSON, "
        "then regenerate this file; never edit the table by hand.",
        "",
        f"Total caps: **{document['total']}** in {len({r['file'] for r in rows})} files. "
        "Classes: " + ", ".join(f"{k} {v}" for k, v in document["by_class"].items()) + ".",
        "",
        "## Classes and actions (CLAUDE.md section 5, decision 457)",
        "",
        "| Class | Meaning | Action |",
        "|---|---|---|",
        "| `configurable` | The cap clamps a user or deployment choice (timeout, retry, call "
        "count, concurrency, machine- or model-dependent size, token budget, retrieval limit, "
        "topology). | "
        "`drop`: A3/A4 remove the source ceiling (a storage bound may remain). "
        "`drop-with-setting`: an evidence field that records such a value; dropped or raised "
        "in the same change as its setting. |",
        "| `protocol-bound` | Wire, schema, storage, mathematical or provider-documented range; "
        "implementation capability. | `keep` with the reason in the row. |",
        "| `artifact-bound` | Property of the pinned model or provider model family, or the "
        "SQLite INTEGER storage limit of a ledger column or evidence integer. | `keep`. |",
        "| `safety-bound` | Backstop against hostile or corrupt input (payload bytes, archive and "
        "parser bounds, connection counts, PIN policy); decision 457 Q4. | `keep` with the "
        "reason. |",
        "| `test-only` | Used only by tests. | `keep`. (None today: every cap is runtime "
        "source.) |",
        "| `defect` | Pinned choice that is not shown to be an integrity limit. | `decide`: "
        "the PM or user rules in A3/A4; the finish line allows none. |",
        "",
        "## Rows",
        "",
        "| # | File | Scope | Field | Cap | Other bounds | Class | Action | Reason |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    # Reasons repeat across hundreds of rows: a row cites the legend id (first appearance order).
    legend: dict[str, str] = {}
    for row in rows:
        legend.setdefault(row["reason"], f"R{len(legend) + 1}")
    for number, row in enumerate(rows, start=1):
        cells = [
            str(number),
            f"`{row['file'].removeprefix('image_correction/')}`",
            f"`{row['scope']}`",
            f"`{row['field']}`",
            f"`{row['value']}`",
            f"`{row['bounds']}`" if row["bounds"] else "-",
            row["class"],
            row["action"],
            legend[row["reason"]],
        ]
        lines.append("| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |")
    lines += ["", "## Reasons", "", "| Id | Class | Rows | Reason |", "|---|---|---|---|"]
    for reason, identifier in legend.items():
        cited = [row for row in rows if row["reason"] == reason]
        cells = [identifier, cited[0]["class"], str(len(cited)), reason]
        lines.append("| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |")
    lines += [
        "",
        "## Ceiling-free fields (PM rulings on the merge of the route-A line)",
        "",
        "Fields without any upper bound in source: the configured value is the guard on "
        "untrusted input. `required` means the field has no source default. "
        "`tests/unit/test_le_cap_ratchet.py` fails when one of them gains an `le=`/`lt=` or "
        "a default.",
        "",
        "| File | Scope | Field | Required | Class | Reason |",
        "|---|---|---|---|---|---|",
    ]
    for site in document["ceiling_free"]:
        cells = [
            f"`{site['file'].removeprefix('image_correction/')}`",
            f"`{site['scope']}`",
            f"`{site['field']}`",
            "yes" if site["required"] else "no",
            site["class"],
            site["reason"],
        ]
        lines.append("| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |")
    lines += [
        "",
        "## Sample of `protocol-bound`/`artifact-bound`/`safety-bound` rows opened in full (A4)",
        "",
        "Every row was classified from its declaration; these were additionally opened with "
        "their constants, callers and tests to confirm the reason:",
        "",
    ]
    lines += [f"- {name}" for name in document["sampled_opened"]]
    return "\n".join(lines) + "\n"

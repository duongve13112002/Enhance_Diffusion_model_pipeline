"""Apply exactly the nine archived-parent-attributed SQLite profile replacements."""

import json
from pathlib import Path

root = Path(__file__).resolve().parents[3]
rows = json.loads((root / "tasks/reports/r3-merge2-sqlite/pin-attribution.json").read_text(encoding="utf-8"))
path = root / "tests/unit/test_auto_reference_off_golden.py"
text = path.read_text(encoding="utf-8")
assert len(rows) == 9
for row in rows:
    old, new = row["old_parent_pin"], row["new_candidate_pin"]
    assert text.count(old) == 1, row["profile"]
    assert row["deltas"]["parent"]
    text = text.replace(old, new)
path.write_text(text, encoding="utf-8", newline="\n")

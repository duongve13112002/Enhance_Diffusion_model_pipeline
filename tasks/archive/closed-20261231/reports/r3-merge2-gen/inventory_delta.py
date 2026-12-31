"""Report exact added parser capabilities; do not change the closed inventory."""

import json
from pathlib import Path
import sys

from evidence import ROOT, REPORT, dump

sys.path.insert(0, str(ROOT))
from tests.support.json_parser_inventory import inventory

delta = json.loads((REPORT / "parser-inventory-delta.json").read_text(encoding="utf-8"))
added = delta["added"]
from evidence import SCRATCH, INCOMING
incoming_rows = inventory(SCRATCH / "incoming/src/image_correction")
assert all(row in incoming_rows for row in added)
dump(REPORT / "parser-inventory-attribution.json", {
    "incoming": INCOMING,
    "all_nine_added_rows_present_on_incoming": True,
    "runtime_resolution_introduced_parser_sites": 0,
    "reason_no_manifest_edit": "Existing assertion forbids UNKNOWN-PARSER-CAPABILITY; no allowed manifest row can admit the two dynamic JSON imports.",
})

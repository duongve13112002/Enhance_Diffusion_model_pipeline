"""Add only bound-proven generation parser rows; do not widen capability rules."""

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from tests.support.json_parser_inventory import inventory

REPORT = ROOT / "tasks/reports/r3-merge2-sqlite"
path = ROOT / "tests/fixtures/r3_depth_inventory.json"
manifest = json.loads(path.read_text(encoding="utf-8"))
actual = inventory(ROOT / "src/image_correction")
metadata = {"class", "reason", "upstream", "byte_cap"}
expected = [{key: value for key, value in row.items() if key not in metadata} for row in manifest]
added = [row for row in actual if row not in expected]
removed = [row for row in expected if row not in actual]
assert not removed, removed
bounds = {
    ("editor_process.py", "_decode_generation_result"): "configured EditorProcessConfig.max_frame_bytes; read_frame bounds bytes and stored depth before materializing frame",
    ("image_generation.py", "strict_generation_json"): "ingress callers bound request max_bytes, client max_response_bytes, or evidence 1048576 before this parse",
    ("image_generation.py", "parse_generation_requests"): "configured worker max_frame_bytes via read_frame before batch decoding; at most MAX_BATCH_ITEMS (8)",
    ("image_generation_client.py", "generate"): "configured max_response_bytes before strict_generation_json; receipt is derived from that same bounded tree",
    ("qwen21_editor.py", "__post_init__"): "MAX_CONFIG_BYTES=262144 enforced by _generation_policy_json before parse",
    ("qwen21_editor.py", "generation_settings"): "MAX_CONFIG_BYTES=262144 enforced by _generation_policy_json before parse",
    ("qwen21_editor.py", "_generation_precision_scope"): "MAX_CONFIG_BYTES=262144 enforced by _generation_policy_json before parse",
}
assert len(added) == 7, added
rows = {}
for row in added:
    key = row["file"], row["function"]
    assert key in bounds and row["bounded"] and row["parser"] in {"loads_bounded", "validate_json_bounded"}, row
    assert "max_depth=MAX_STORED_JSON_DEPTH" in row["call"]
    rows[key] = dict(row, **{
        "class": "BOUNDED", "reason": "Stored generation JSON is guarded at depth 64 before recursive parsing; byte-bound ownership is explicit.",
        "upstream": "GEN-QI21 merged into SQLite-P2 integration; no new parser allowance", "byte_cap": bounds[key],
    })
by_identity = {(row["file"], row["function"], row["parser"], row["ordinal"]): row for row in manifest}
for row in rows.values():
    by_identity[row["file"], row["function"], row["parser"], row["ordinal"]] = row
result = [by_identity[row["file"], row["function"], row["parser"], row["ordinal"]] for row in actual]
path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
(REPORT / "parser-classification.json").write_text(json.dumps({"added": list(rows.values()), "removed": removed,
    "former_dynamic_imports": "Both __import__('json').dumps calls are now statically imported json.dumps serialization, not decoders. No inventory exemption or resolver change."}, indent=2) + "\n", encoding="utf-8", newline="\n")
print("Added bounded rows:", len(rows))

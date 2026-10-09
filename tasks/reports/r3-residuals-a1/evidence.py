"""Scoped byte attribution and closed-inventory refresh; no credential or runtime calls."""

# The standalone report bootstraps its test helpers from this exact source tree.
# ruff: noqa: E402

from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, ROOT.as_posix())
sys.path.insert(0, (ROOT / "tests/unit").as_posix())

from test_reviewed_authorizations import _stored_review_probe

import image_correction
from image_correction.config import load_runtime_settings
from image_correction.reviewed_authorizations import (
    encode_reviewed_execution_authorization,
    runtime_config_sha256,
)
from tests.support.json_parser_inventory import inventory

assert Path(image_correction.__file__).resolve().parent == ROOT / "src/image_correction"


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8", newline="\n")


def differences(old, new, prefix=""):
    if isinstance(old, dict) and isinstance(new, dict):
        return [
            row
            for key in sorted(old.keys() | new.keys())
            for row in differences(old.get(key), new.get(key), f"{prefix}.{key}".strip("."))
        ]
    return [] if old == new else [{"path": prefix, "old": old, "new": new}]


pin = ROOT / "tests/fixtures/reviewed-authorization-v2-a3-pin.json"
legacy = ROOT / "tests/fixtures/reviewed-authorization-v2-qwen-local.json"
old = (legacy if legacy.exists() else pin).read_bytes().removesuffix(b"\n")
_, _, authorization, _ = _stored_review_probe()
new = encode_reviewed_execution_authorization(
    replace(authorization, created_at=datetime(2028, 1, 1, tzinfo=UTC))
)
rows = differences(json.loads(old), json.loads(new))
assert {row["path"] for row in rows} == {
    "support_request.reviewed_plan.provenance.planner_provider_id",
    "visual_context.planner_provider_id",
    "support_request.expected_sam_provenance.tf32",
}, rows
assert all(
    row["old"] == "qwen-local" and row["new"] == "qwen-requirement-planner"
    for row in rows
    if row["path"].endswith("planner_provider_id")
)
first = next(index for index, pair in enumerate(zip(old, new, strict=False)) if pair[0] != pair[1])
write_json(
    Path(__file__).with_name("authorization-pin-attribution.json"),
    {
        "baseline": "6a246ac",
        "first_byte_mismatch": first,
        "pre_PREC_first_byte_mismatch": 4906,
        "fields": rows,
        "old_sha256": hashlib.sha256(old).hexdigest(),
        "new_sha256": hashlib.sha256(new).hexdigest(),
        "cause": (
            "29305d0 canonicalized test planner IDs in test_support_assembly._reviewed; "
            "merged f9b2441"
        ),
        "fields_added": ["support_request.expected_sam_provenance.tf32 (PREC c5c0fd6)"],
    },
)
legacy.write_bytes(old + b"\n")
pin.write_bytes(new + b"\n")

manifest = ROOT / "tests/fixtures/r3_depth_inventory.json"
previous = json.loads(manifest.read_text(encoding="utf-8"))
actual = inventory(ROOT / "src/image_correction")
print(json.dumps([r for r in actual if r["file"].startswith("dino_")], indent=2))
kept = [
    row
    for row in previous
    if row["file"] not in {"config.py", "dino_artifacts.py", "dino_server.py", "dino_smoke.py"}
]
config = [row for row in actual if row["file"] == "config.py"]
assert {row["parser"] for row in config} == {"class-base:yaml.SafeLoader", "yaml.load"}
for row in config:
    row.update(
        {
            "class": "YAML-separate",
            "reason": (
                "PyYAML 6.0.3 SafeConstructor only; loader rejects duplicates, "
                "caps physical/alias depth at 64 and refuses cycles before construction. "
                "Input cap: MAX_CONFIG_BYTES=262144; read at most cap + 1. "
                "ConstructorError and mapping/sequence events are passive types; "
                "SAFE_MEMBERS enumerates them individually. Unsafe constructors "
                "remain inventoried/refused."
            ),
        }
    )
    kept.append(row)
lookup = {(r["file"], r["function"], r["parser"], r["ordinal"], r["call"]): r for r in kept}
ordered = []
for row in actual:
    key = (row["file"], row["function"], row["parser"], row["ordinal"], row["call"])
    if row["file"] in {"dino_artifacts.py", "dino_server.py"}:
        assert row["parser"] in {"json_depth.loads_bounded", "json_depth.validate_json_bounded"}
        assert "max_depth=" in row["call"]
        row.update(
            **{"class": "BOUNDED"},
            reason="DINO 6a246ac: relative .json_depth import is the project-owned bounded "
            "decoder: metadata depth 64 / read_metadata cap 1048576; server admission "
            "depth 16 / configured max_request_bytes read bound precede decode. "
            "The static resolver records the relative spelling without claiming bounded=True; "
            "no parser or dynamic import allowance is added.",
        )
        ordered.append(row)
        continue
    if row["file"] == "dino_smoke.py":
        assert row["parser"] == "json.loads" and row["function"] == "run_smoke"
        row.update(
            **{"class": "LIBRARY-INTERNAL"},
            reason="Accepted DINO 6a246ac smoke-only committed catalog reader; read_metadata "
            "caps bytes before json.loads. No request decoder or library allowance. "
            "Explicit inherited residual: this reader has no JSON depth guard; byte-bound "
            "inventory classification does not claim depth safety.",
            byte_cap="dino_artifacts.read_metadata / MAX_DINO_METADATA_BYTES=1048576",
        )
        ordered.append(row)
        continue
    assert key in lookup, row
    ordered.append(lookup.pop(key))
assert len([r for r in ordered if r["file"] == "dino_artifacts.py"]) == 4
assert not lookup, lookup
write_json(manifest, ordered)

profile_pins = {}
for profile in ("configs/dev.yaml", "configs/linux-h200.yaml"):
    profile_pins[profile] = runtime_config_sha256(load_runtime_settings(profile, ROOT))
write_json(Path(__file__).with_name("profile-pins.json"), profile_pins)
print(
    json.dumps(
        {"authorization_drift": rows, "first_byte_mismatch": first, "profile_pins": profile_pins},
        indent=2,
    )
)

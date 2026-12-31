"""Prove the R1 profile delta without rebinding any historical runtime evidence."""

import json
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
KEYS = {"sqlite_driver", "sqlite_minimum_version", "sqlite_accepted_risk"}
rows = []
for name in ("dev.yaml", "linux-h200.yaml", "claude-vlm.example.yaml"):
    relative = f"configs/{name}"
    previous = subprocess.run(
        ["git", "show", f"6a246ac:{relative}"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    old = yaml.safe_load(previous)
    new = yaml.safe_load((ROOT / relative).read_text(encoding="utf-8"))
    before = old["claude"]["ledger"]
    after = new["claude"]["ledger"]
    assert set(after) - set(before) == KEYS and not set(before) - set(after)
    assert {key: value for key, value in after.items() if key not in KEYS} == before
    for key in sorted(KEYS):
        rows.append(
            {
                "profile": relative,
                "path": f"claude.ledger.{key}",
                "old": "absent",
                "new": after[key],
                "authority": "decision 198d / R-095",
            }
        )
    new["claude"]["ledger"] = before
    assert old == new, relative
Path(__file__).with_name("profile-attribution.json").write_text(
    json.dumps(rows, indent=2) + "\n", encoding="utf-8", newline="\n"
)
print("9 fields attributed; no other profile leaf changed")

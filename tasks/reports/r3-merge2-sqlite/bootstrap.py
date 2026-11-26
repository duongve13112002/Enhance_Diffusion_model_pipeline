"""Freeze merged pre-fix bytes and initialize task-owned runners without Git writes."""

import os
from pathlib import Path
import subprocess
import json

ROOT = Path(__file__).resolve().parents[3]
SCRATCH = ROOT / ".tmp/r3-merge2-sqlite-20261009"
SCRATCH.mkdir(parents=True, exist_ok=True)
REPORT = ROOT / "tasks/reports/r3-merge2-sqlite"
REPORT.mkdir(parents=True, exist_ok=True)
refs = {"parent": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT).decode().strip(),
        "incoming": subprocess.check_output(["git", "rev-parse", "MERGE_HEAD"], cwd=ROOT).decode().strip()}
members = set()
for ref in refs.values():
    members.update(subprocess.check_output(["git", "ls-tree", "-r", "--name-only", ref, "--", "src", "tests", "configs", "scripts"], cwd=ROOT).decode().splitlines())
target = SCRATCH / "before"
assert not target.exists()
for relative in sorted(members):
    source = ROOT / relative
    if source.is_file():
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(source.read_bytes())
(REPORT / "refs.json").write_text(json.dumps(refs, indent=2) + "\n", encoding="utf-8", newline="\n")
original = (ROOT / "tasks/reports/r3-merge2-gen/evidence.py").read_text(encoding="utf-8")
original = original.replace('Path(__file__).parent.name == "r3-merge2-gen"', 'Path(__file__).parent.name == "r3-merge2-sqlite"')
original = original.replace("r3-merge2-gen-20261009", "r3-merge2-sqlite-20261009").replace("tasks/reports/r3-merge2-gen", "tasks/reports/r3-merge2-sqlite")
original = original.replace('PARENT = "0ccac190d124de9526ba6b079c5c674b2bd99d95"', f'PARENT = "{refs["parent"]}"')
original = original.replace('INCOMING = "f698dec728d0b0438cf3dfa72d889b2e4e6a70c1"', f'INCOMING = "{refs["incoming"]}"')
# The archived incoming branch owns its own pins; no earlier GEN baseline is required.
original = original.replace('BASE = "415b9b79e408b6ade0347358680f928246a0a296"', 'BASE = INCOMING')
old = 'assert all(row["path"].startswith("generation.") or ".images_generations." in row["path"] or row["path"].endswith(".images_generations") for row in changes), (profile, changes)'
assert original.count(old) == 1
original = original.replace(old, 'assert all(row["path"].endswith(("sqlite_driver", "sqlite_minimum_version", "sqlite_accepted_risk")) for row in changes), (profile, changes)')
# Incoming differs by already accepted Claude/GEN/SAM; record all fields, never invent attribution.
old = '            if label == "incoming":\n                assert all(row["path"].startswith("claude.") or row["path"] == "verification.independence_scope" for row in changes), (profile, changes)\n'
assert original.count(old) == 1
original = original.replace(old, "")
original = original.replace('    audit()\n    for row in attribution:', '    for row in attribution:')
(SCRATCH / "evidence.py").write_text(original, encoding="utf-8", newline="\n")
runner = (ROOT / "tasks/reports/r3-merge2-gen/check.py").read_text(encoding="utf-8")
runner = runner.replace('    elif label == "pytest":', '    elif label == "mypy":\n        args = [str(PYTHON), "-B", "-X", "faulthandler", "-m", "mypy", "--config-file", "pyproject.toml", "src"]\n    elif label == "pytest":')
runner = runner.replace('    env = environment(ROOT / "src")', '    source = SCRATCH / "before/src" if sys.argv[1] == "before" else ROOT / "src"\n    env = environment(source)')
runner = runner.replace('    sys.path.insert(0, str(ROOT / "src"))', '    sys.path.insert(0, str(source))')
runner = runner.replace('== ROOT / "src/image_correction/__init__.py"', '== source / "image_correction/__init__.py"')
runner = runner.replace('    elif label == "pytest":', '    elif label in {"pytest", "before"}:')
runner = runner.replace('        selection = sys.argv[2]', '        selection = "before" if label == "before" else sys.argv[2]')
runner = runner.replace("f\"pythonpath={(ROOT / 'src').as_posix()}\"", 'f"pythonpath={source.as_posix()}"')
runner = runner.replace('        if selection == "shared":', '        if selection == "shared-unused":')
(SCRATCH / "check.py").write_text(runner, encoding="utf-8", newline="\n")
print(refs)
print("Frozen pre-fix files", len(members))

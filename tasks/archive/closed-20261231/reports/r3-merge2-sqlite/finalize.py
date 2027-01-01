"""Inspect frozen merge bytes and remove only this session's owned scratch."""

from __future__ import annotations

import ast
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[3]
REPORT = Path(__file__).parent
SCRATCH = ROOT / ".tmp/r3-merge2-sqlite-20261009"


def save(name: str, value: object) -> None:
    (REPORT / name).write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8", newline="\n")


def main() -> None:
    assert Path.cwd() == ROOT
    if sys.argv[1] == "inspect":
        refs = json.loads((REPORT / "refs.json").read_text(encoding="utf-8"))
        hashes = json.loads((REPORT / "candidate-files.json").read_text(encoding="utf-8"))
        assert all(hashlib.sha256((ROOT / relative).read_bytes()).hexdigest() == value for relative, value in hashes.items())
        original = subprocess.check_output(["git", "show", refs["parent"] + ":tests/unit/test_auto_reference_off_golden.py"], cwd=ROOT).decode()
        current = (ROOT / "tests/unit/test_auto_reference_off_golden.py").read_text(encoding="utf-8")
        gates = {}
        for name in ("BASE_EDIT_BUNDLE", "BASE_EDIT_OUTCOME", "BASE_NO_OP_OUTCOME"):
            def value(text: str) -> str:
                node = next(item for item in ast.parse(text).body if isinstance(item, ast.Assign) and any(isinstance(target, ast.Name) and target.id == name for target in item.targets))
                return ast.literal_eval(node.value)
            assert value(original) == value(current)
            gates[name] = value(current)
        stats = {}
        for label in ("before", "regression", "core", "supplement"):
            cases = list(ET.parse(REPORT / f"{label}.xml").getroot().iter("testcase"))
            failed = sum(case.find("failure") is not None for case in cases)
            errors = sum(case.find("error") is not None for case in cases)
            skipped = sum(case.find("skipped") is not None for case in cases)
            stats[label] = {"passed": len(cases) - failed - errors - skipped, "failed": failed, "errors": errors, "skipped": skipped}
        save("self-review.json", {"frozen_source_profile_matches": len(hashes), "gate_pins": gates, "tests": stats})
        for name in ("bootstrap.py", "resolve.py", "inventory.py", "pins.py", "check.py", "evidence.py", "audit.py", "mutants.py", "diagnose.py"):
            shutil.copyfile(SCRATCH / name, REPORT / name)
        print(json.dumps(stats))
    elif sys.argv[1] == "cleanup":
        target = SCRATCH.resolve()
        assert target == ROOT / ".tmp/r3-merge2-sqlite-20261009"
        files, directories = [], []
        total = 0

        def collect(path: Path) -> None:
            nonlocal total
            info = path.lstat()
            assert not stat.S_ISLNK(info.st_mode)
            assert not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            assert path.resolve().is_relative_to(target)
            if stat.S_ISDIR(info.st_mode):
                with os.scandir(path) as items:
                    children = [Path(item.path) for item in items]
                for child in children:
                    collect(child)
                directories.append(path)
            else:
                total += info.st_size
                files.append(path)
        collect(target)
        for path in files:
            path.unlink()
        for path in directories:
            path.rmdir()
        receipt = {"bytes_reclaimed": total, "files": len(files), "directories": len(directories), "root": str(target), "exists_after": target.exists()}
        save("cleanup.json", receipt)
        print(json.dumps(receipt))
    else:
        raise AssertionError(sys.argv[1])


if __name__ == "__main__":
    main()

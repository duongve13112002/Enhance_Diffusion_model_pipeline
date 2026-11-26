"""Verify the resolved merge without Git writes; clean only this session's owned scratch."""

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
REPORT = Path(__file__).resolve().parent
SCRATCH = ROOT / ".tmp/r3-merge2-gen-20261009"
PARENT = "0ccac190d124de9526ba6b079c5c674b2bd99d95"
INCOMING = "f698dec728d0b0438cf3dfa72d889b2e4e6a70c1"


def save(name: str, value: object) -> None:
    (REPORT / name).write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8", newline="\n")


def method(text: str, name: str) -> ast.FunctionDef:
    tree = ast.parse(text)
    runtime = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "RuntimeSettings")
    return next(node for node in runtime.body if isinstance(node, ast.FunctionDef) and node.name == name)


def main() -> None:
    assert Path.cwd() == ROOT
    if sys.argv[1] == "inspect":
        hashes = json.loads((REPORT / "candidate-files.json").read_text(encoding="utf-8"))
        assert all(hashlib.sha256((ROOT / relative).read_bytes()).hexdigest() == digest for relative, digest in hashes.items())
        source = (ROOT / "src/image_correction/config.py").read_text(encoding="utf-8")
        bodies = {}
        for ref, name in ((PARENT, "validate_claude_boundary"), (INCOMING, "validate_managed_generation_binding")):
            original = subprocess.check_output(["git", "show", f"{ref}:src/image_correction/config.py"], cwd=ROOT).decode()
            assert ast.dump(method(original, name)) == ast.dump(method(source, name))
            bodies[name] = f"AST identical to {ref}"
        pins = (ROOT / "tests/unit/test_auto_reference_off_golden.py").read_text(encoding="utf-8")
        original = subprocess.check_output(["git", "show", f"{PARENT}:tests/unit/test_auto_reference_off_golden.py"], cwd=ROOT).decode()
        gates = {}
        for name in ("BASE_EDIT_BUNDLE", "BASE_EDIT_OUTCOME", "BASE_NO_OP_OUTCOME"):
            def value(text: str) -> str:
                node = next(item for item in ast.parse(text).body if isinstance(item, ast.Assign) and any(isinstance(target, ast.Name) and target.id == name for target in item.targets))
                return ast.literal_eval(node.value)
            assert value(pins) == value(original)
            gates[name] = value(pins)
        totals = {}
        for label in ("core", "shared"):
            cases = list(ET.parse(REPORT / f"{label}.xml").getroot().iter("testcase"))
            failures = sum(case.find("failure") is not None for case in cases)
            errors = sum(case.find("error") is not None for case in cases)
            skipped = sum(case.find("skipped") is not None for case in cases)
            totals[label] = {"passed": len(cases) - failures - errors - skipped, "failed": failures, "errors": errors, "skipped": skipped}
        save("self-review.json", {"frozen_source_and_profiles_match": len(hashes), "validators": bodies, "gate_pins_unchanged": gates, "tests": totals})
        print(json.dumps(totals))
        for name in ("evidence.py", "check.py", "resolve.py", "inventory_delta.py"):
            shutil.copyfile(SCRATCH / name, REPORT / name)
    elif sys.argv[1] == "cleanup":
        target = SCRATCH.resolve()
        assert target == ROOT / ".tmp/r3-merge2-gen-20261009"
        files: list[Path] = []
        directories: list[Path] = []
        total = 0

        def collect(path: Path) -> None:
            nonlocal total
            info = path.lstat()
            assert not stat.S_ISLNK(info.st_mode)
            assert not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            assert path.resolve().is_relative_to(target)
            if stat.S_ISDIR(info.st_mode):
                with os.scandir(path) as entries:
                    children = [Path(entry.path) for entry in entries]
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
        result = {"bytes_reclaimed": total, "files": len(files), "directories": len(directories), "root": str(target), "exists_after": target.exists()}
        save("cleanup.json", result)
        print(json.dumps(result))
    else:
        raise AssertionError(sys.argv[1])


if __name__ == "__main__":
    main()

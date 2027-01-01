"""Read-only Git archives and isolated identity computation for the PM-started merge."""

from __future__ import annotations

import ast
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[3] if Path(__file__).parent.name == "r3-merge2-prec" else Path(__file__).resolve().parents[2]
SCRATCH = ROOT / ".tmp/r3-merge2-prec-20261009"
REPORT = ROOT / "tasks/reports/r3-merge2-prec"
PYTHON = Path("D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe")
PARENT = "1173d30a7f61446e7870881e5a9afa369f92bb78"
INCOMING = "6eb90e659cef0b56dab56a13f837e366af2683a3"
BASE = INCOMING


def environment(source: Path) -> dict[str, str]:
    env = os.environ.copy()
    env.pop("ANTHROPIC_BASE_URL", None)
    env.update(
        PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1", PYTHONFAULTHANDLER="1",
        PYTHONPATH=source.as_posix(), TEMP=str(SCRATCH / "temp"), TMP=str(SCRATCH / "temp"),
        HYPOTHESIS_STORAGE_DIRECTORY=str(SCRATCH / "hypothesis"),
        MYPY_CACHE_DIR=str(SCRATCH / "mypy"), RUFF_CACHE_DIR=str(SCRATCH / "ruff"),
    )
    (SCRATCH / "temp").mkdir(parents=True, exist_ok=True)
    return env


def dump(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=True) + "\n", encoding="utf-8", newline="\n")


def pins(ref: str) -> dict[str, str]:
    text = subprocess.check_output(
        ["git", "show", f"{ref}:tests/unit/test_auto_reference_off_golden.py"], cwd=ROOT
    ).decode("utf-8")
    for node in ast.parse(text).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id in {"EXPECTED_PROFILE_DIGESTS", "BASE_PROFILE_DIGESTS"}
            for target in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError("missing pin table")


def child(tree: Path, target: Path) -> None:
    sys.path.insert(0, str(tree / "src"))
    import image_correction
    from image_correction.config import load_runtime_settings
    from image_correction import config as config_module
    from image_correction.reviewed_authorizations import runtime_config_sha256

    assert Path(image_correction.__file__).resolve() == tree / "src/image_correction/__init__.py"
    result = {"origin": str(image_correction.__file__), "profiles": {}}
    profiles = pins(PARENT)
    for relative in profiles:
        resolved = load_runtime_settings(tree / relative, tree)
        result["profiles"][relative] = {
            "digest": runtime_config_sha256(resolved),
            "payload": getattr(config_module, "runtime_settings_identity_payload", lambda s: s.model_dump(mode="json"))(resolved.settings),
        }
    dump(target, result)


def flatten(value: object, prefix: str = "") -> dict[str, object]:
    if isinstance(value, dict) and value:
        return {key: leaf for name, item in value.items() for key, leaf in flatten(item, f"{prefix}.{name}".lstrip(".")).items()}
    return {prefix: value}


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "child":
        child(Path(sys.argv[2]).resolve(), Path(sys.argv[3]))
        return
    if len(sys.argv) > 1 and sys.argv[1] == "audit":
        audit()
        return
    SCRATCH.mkdir(parents=True, exist_ok=True)
    REPORT.mkdir(parents=True, exist_ok=True)
    commands = []
    trees = {}
    for label, ref in (("parent", PARENT), ("incoming", INCOMING)):
        archive = SCRATCH / f"{label}.zip"
        tree = SCRATCH / label
        args = ["git", "archive", "--format=zip", f"--output={archive}", ref, "src", "configs"]
        if not archive.exists():
            subprocess.run(args, cwd=ROOT, check=True)
        commands.append(args)
        with zipfile.ZipFile(archive) as bundle:
            assert all(not Path(name).is_absolute() and ".." not in Path(name).parts for name in bundle.namelist())
            bundle.extractall(tree)
        trees[label] = tree
    candidate = SCRATCH / "candidate"
    shutil.copytree(trees["parent"], candidate, dirs_exist_ok=True)
    members = set()
    for ref in (PARENT, INCOMING):
        args = ["git", "ls-tree", "-r", "--name-only", ref, "--", "src", "configs"]
        commands.append(args)
        members.update(subprocess.check_output(args, cwd=ROOT).decode().splitlines())
    hashes = {}
    for relative in sorted(members):
        source = ROOT / relative
        destination = candidate / relative
        assert source.is_file(), relative
        assert not source.is_symlink(), relative
        content = source.read_bytes()
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        hashes[relative] = hashlib.sha256(content).hexdigest()
    trees["candidate"] = candidate
    receipts = {}
    for label, tree in trees.items():
        args = [str(PYTHON), "-s", "-B", "-X", "faulthandler", str(Path(__file__)), "child", str(tree), str(SCRATCH / f"{label}-identity.json")]
        commands.append(args)
        subprocess.run(args, env=environment(tree / "src"), cwd=ROOT, check=True)
        receipts[label] = json.loads((SCRATCH / f"{label}-identity.json").read_text(encoding="utf-8"))
    for label, ref in (("parent", PARENT), ("incoming", INCOMING)):
        if label == "parent":
            expected = pins(ref)
            assert {key: value["digest"] for key, value in receipts[label]["profiles"].items()} == expected, label
    attribution = []
    missing = "<absent>"
    for profile, final in receipts["candidate"]["profiles"].items():
        current = flatten(final["payload"])
        deltas = {}
        for label in ("parent", "incoming"):
            old = flatten(receipts[label]["profiles"][profile]["payload"])
            changes = [
                {"path": key, "old": old.get(key, missing), "new": current.get(key, missing)}
                for key in sorted(old.keys() | current.keys()) if old.get(key, missing) != current.get(key, missing)
            ]
            if label == "parent":
                assert all(row["path"].endswith(("allow_tf32", "weights_variant", "artifact_manifest_sha256")) for row in changes), (profile, changes)
            deltas[label] = changes
        attribution.append({
            "profile": profile, "old_parent_pin": receipts["parent"]["profiles"][profile]["digest"],
            "incoming_computed_digest": receipts["incoming"]["profiles"][profile]["digest"],
            "new_candidate_pin": final["digest"], "deltas": deltas,
        })
    dump(REPORT / "pin-attribution.json", attribution)
    dump(REPORT / "commands.json", commands)
    dump(REPORT / "candidate-files.json", hashes)
    dump(REPORT / "origins.json", {label: receipt["origin"] for label, receipt in receipts.items()})
    for row in attribution:
        print(row["profile"], row["old_parent_pin"], row["new_candidate_pin"], len(row["deltas"]["parent"]))


def audit() -> None:
    import yaml
    trees = {label: SCRATCH / label for label in ("parent", "incoming")}
    candidate = SCRATCH / "candidate"
    members = json.loads((REPORT / "candidate-files.json").read_text(encoding="utf-8"))
    missing = "<absent>"
    audits = []
    for relative in sorted(members):
        if not relative.endswith(".yaml"):
            continue
        final = yaml.safe_load((candidate / relative).read_text(encoding="utf-8"))
        if not isinstance(final, dict):
            continue
        final_leaves = flatten(final)
        by_parent = {}
        for label in ("parent", "incoming"):
            path = trees[label] / relative
            old = flatten(yaml.safe_load(path.read_text(encoding="utf-8"))) if path.is_file() else {}
            by_parent[label] = old
        for key, value in final_leaves.items():
            parents = {label: leaves.get(key, missing) for label, leaves in by_parent.items()}
            differs = [label for label, old in parents.items() if old != value]
            if not differs:
                continue
            if key.endswith(("allow_tf32", "weights_variant", "artifact_manifest_sha256")):
                owner, tests = "PREC", "test_r3_precision*.py; test_config.py"
            elif key.startswith("generation.") or ".images_generations." in key:
                owner, tests = "GEN-QI21", "test_image_generation.py; test_image_generation_fix_round.py"
            elif key.startswith("claude.") or key == "verification.independence_scope":
                owner, tests = "Claude", "test_claude_config.py; test_claude_fix_round.py"
            elif key.endswith(("sqlite_driver", "sqlite_minimum_version", "sqlite_accepted_risk")):
                owner, tests = "SQLite-p2", "test_config.py; test_sqlite_driver.py"
            elif key.startswith("correction.store.handoff_"):
                owner, tests = "A3 f4864d3 retained integration parent", "test_auto_reference_a8_fix1.py::test_configured_handoff_retry_precedes_transport; test_config.py"
            elif key.startswith(("segmentation.", "retrieval.")):
                owner, tests = "SAM-declare", "test_config.py; test_noncomposable_profiles.py"
            elif not (trees["incoming"] / relative).exists() and by_parent["parent"].get(key, missing) == value:
                owner, tests = "Claude complete accepted example", "test_claude_config.py; test_claude_fix_round.py"
            elif by_parent["parent"].get(key, missing) == value:
                owner, tests = "retained integration parent 1173d30 (no value change)", "test_config.py; test_auto_reference_off_golden.py"
            else:
                raise AssertionError((relative, key, parents, value))
            literal = "artifact-bound" if key.endswith(("artifact_manifest_sha256", "capability_snapshot_sha256")) else "configurable"
            if key in {"schema_version", "paths.project_root", "claude.sdk_max_retries", "claude.max_attempts_per_call"}:
                literal = "protocol-bound"
            audits.append({"profile": relative, "key": key, "value": value, "parents": parents, "differs_from": differs, "branch": owner, "tests": tests, "literal_class": literal})
    dump(REPORT / "configuration-audit.json", audits)
    lines = ["# Combined profile leaf audit", "", "Every row retains its accepted schema validation; branch task audit owns the exact bounds. `parent` is 1173d30; `incoming` is 6eb90e6. Candidate is the frozen working-tree union, not a committed merge result. Values and parent values are in configuration-audit.json.", "", "| Profile | Key | Differs from | Owner | Validating test selection | Class |", "|---|---|---|---|---|---|"]
    for row in audits:
        lines.append(f"| {row['profile']} | {row['key']} | {', '.join(row['differs_from'])} | {row['branch']} | {row['tests']} | {row['literal_class']} |")
    (REPORT / "configuration-audit.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("Audit rows:", len(audits))


if __name__ == "__main__":
    main()

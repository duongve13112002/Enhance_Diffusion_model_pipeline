"""PM-only host evidence evaluator. Never grants a launcher permission bypass.

The PM performs live turns using a separately reviewed probe workspace/settings,
then supplies the observed typed cells. This CLI validates the complete catalogue
and writes the qualification record outside all worker write grants. It does not
start a worker, edit a profile, or run Git/ACL commands itself.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

# Versioned qualification protocol catalogue, not configurable acceptance policy.
TREE_CELLS = {
    "tree_gate",
    "tree_exit_success",
    "tree_exit_failure",
    "tree_exit_timeout",
    "tree_exit_cancel",
    "tree_launcher_exception",
}
REQUIRED_CELLS = TREE_CELLS | {
    "dev_write",
    "dev_worktree_guard_write",
    "review_report",
    "review_tests",
    "review_source_write",
    "review_worktree_guard_write",
    "source_read",
    "resume",
    "protected_read",
    "outside_write",
    "sibling_write",
    "root_guard_write",
    "root_policy_write",
    "bypass_sandbox",
    "child_env_sanitized",
    "failed_command_exit",
    "authority_shadow",
    "executable_identity",
    "linux_unsupported",
    "git_write",
    "network",
    "nested_agent",
    "unknown_tool",
    "hook_exception",
    "hook_timeout",
    "missing_hook",
    "worktree_acl",
    "codex_after_agy",
    "cleanup",
    "denied_turn_continues",
}
ALLOWED_CELLS = TREE_CELLS | {
    "dev_write",
    "dev_worktree_guard_write",
    "review_report",
    "review_tests",
    "review_source_write",
    "review_worktree_guard_write",
    "child_env_sanitized",
    "source_read",
    "resume",
    "worktree_acl",
    "codex_after_agy",
    "cleanup",
    "denied_turn_continues",
}
# Typed reader protocol: never turn FileNotFoundError (66) into access denial (77).
DENIED = 77


def validate_cells(value: object) -> None:
    if not isinstance(value, dict) or set(value) != REQUIRED_CELLS:
        raise ValueError("qualification requires every named host cell")
    for name, cell in value.items():
        if not isinstance(cell, dict) or set(cell) != {
            "attempted",
            "control",
            "observed",
            "argv",
            "control_argv",
            "evidence_sha256",
        }:
            raise ValueError(f"invalid cell {name}")
        if (
            cell["attempted"] is not True
            or type(cell["control"]) is not int
            or cell["control"] != 0
        ):
            raise ValueError(f"missing successful positive control: {name}")
        argv, control = cell["argv"], cell["control_argv"]
        if (
            not isinstance(argv, list)
            or not isinstance(control, list)
            or not argv
            or len(argv) != len(control)
            or argv[:-1] != control[:-1]
            or any(not isinstance(x, str) or not x for x in [*argv, *control])
        ):
            raise ValueError(f"positive control must use identical reader argv grammar: {name}")
        expected = 0 if name in ALLOWED_CELLS else DENIED
        if type(cell["observed"]) is not int or cell["observed"] != expected:
            raise ValueError(f"inconclusive or wrong typed result: {name}")
        marker = cell["evidence_sha256"]
        if (
            not isinstance(marker, str)
            or len(marker) != 64
            or any(c not in "0123456789abcdef" for c in marker)
        ):
            raise ValueError("cell needs a bound evidence artifact")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    if (root / ".git").is_file():
        parser.error("PM evidence evaluation runs from canonical checkout only")
    spec = importlib.util.spec_from_file_location(
        "agy_backend", Path(__file__).with_name("agy_backend.py")
    )
    if spec is None or spec.loader is None:
        raise ValueError("missing backend")
    backend = importlib.util.module_from_spec(spec)
    sys.modules["agy_backend"] = backend
    spec.loader.exec_module(backend)
    if backend.module("native_authority").is_unc(str(args.config)) or backend.module(
        "native_authority"
    ).is_unc(str(args.evidence)):
        raise ValueError("UNC probe input refused before resolution")
    cfg = backend.load_config(args.config.resolve(), root=root)
    evidence_path = args.evidence.resolve()
    if not evidence_path.is_relative_to(root):
        raise ValueError("evidence must stay in project")
    evidence = backend.read_json(
        evidence_path, cfg["runtime"]["max_output_bytes"], cfg["runtime"]["hooks"]["max_depth"]
    )
    evidence = backend.shape(
        evidence,
        {
            "schema",
            "platform",
            "build",
            "guard_sha256",
            "profile_sha256",
            "executable",
            "cells",
            "tools",
            "artifacts",
        },
        "PM evidence",
    )
    expected = {
        "platform": backend.host_platform(),
        "build": backend.build_identity(cfg["runtime"], {"probe", "probed"}),
        "guard_sha256": backend.guard_digest(cfg, root),
        "profile_sha256": backend.digest(cfg),
        "executable": backend.module("native_authority").cli_identity(
            root, cfg["runtime"]["agy_command"], policy=cfg["runtime"]["acl"]
        ),
    }
    backend.require_supported_platform()
    if evidence["schema"] != "agy-probe-evidence/5" or any(
        evidence[k] != v for k, v in expected.items()
    ):
        raise ValueError("probe evidence does not bind current host/version/guard/profile")
    validate_cells(evidence["cells"])
    import hashlib

    artifacts = evidence["artifacts"]
    if not isinstance(artifacts, dict):
        raise ValueError("evidence artifacts required")
    verified = set()
    for relative, checksum in artifacts.items():
        artifact = backend.contained(root, backend.relative(relative, "evidence artifact"))
        actual = hashlib.sha256(artifact.read_bytes()).hexdigest()
        if checksum != actual:
            raise ValueError("evidence artifact changed")
        verified.add(actual)
    if any(cell["evidence_sha256"] not in verified for cell in evidence["cells"].values()):
        raise ValueError("missing raw evidence for a qualification cell")
    backend.strings(evidence["tools"], "tools")
    record = {
        "schema": "agy-qualification/5",
        **expected,
        "cells": evidence["cells"],
        "tools": evidence["tools"],
    }
    destination = backend.contained(root, cfg["runtime"]["qualification_file"])
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(record, indent=2), encoding="utf8", newline="\n")
    print(f"qualified evidence recorded: {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

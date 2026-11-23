"""Apply a profile's decision-687 role-ceiling raise to its named Claude window (default: dry run).

The profile's ``claude.ledger.role_ceiling_raise`` names the window's identity ceilings (``base``),
the stored window hash, the authorizing decision and the previous raise; its ``role_limits`` and
``named_escalation_role_limits`` hold the raised absolute values. Without ``--apply`` the ledger is
opened read-only and the script reports what it would do. With ``--apply`` one row is appended to
the ledger's raise chain in one ``BEGIN IMMEDIATE`` transaction; the window id, the total, the
meta rows and every reservation stay untouched, and no ledger is ever created. No credential, no
network, no provider call.

``--config`` is the composed runtime profile the services load (base plus overlays, for example a
``configs/*.local.yaml``), not a raw overlay file: the raise is checked against the resolved
settings. ``--apply`` first runs ``tools/agent-workflow/run_approval_gate.py check`` for that
profile and ``--run`` (the existing checker, unchanged; its report goes to stderr) and refuses
unless it passes. The dry run needs no approval manifest.

Exit status: 0 applied, unchanged or would apply; 1 refused (the reason word is printed).
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import json
import sys
from pathlib import Path

# The approval checker ships with this repository; it is never looked up under --project-root.
APPROVAL_GATE = (
    Path(__file__).resolve().parents[1] / "tools" / "agent-workflow" / "run_approval_gate.py"
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    parser.add_argument(
        "--config", required=True, help="composed runtime profile declaring the raise"
    )
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="append the raise to the ledger (without it: read-only dry run)",
    )
    parser.add_argument("--run", help="approval manifest name; required with --apply")
    parser.add_argument(
        "--approvals-dir", help="passed to run_approval_gate.py (default: its own default)"
    )
    return parser


def approval_passes(args: argparse.Namespace) -> bool:
    """True only when ``run_approval_gate.py check`` exits 0 for this profile and run."""

    if not args.run:
        return False
    spec = importlib.util.spec_from_file_location("run_approval_gate", APPROVAL_GATE)
    if spec is None or spec.loader is None:
        return False
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    command = ["--project-root", str(args.project_root)]
    if args.approvals_dir:
        command += ["--approvals-dir", args.approvals_dir]
    command += ["check", "--run", args.run, "--profile", args.config]
    with contextlib.redirect_stdout(sys.stderr):  # stdout carries only this script's JSON
        return bool(gate.main(command) == 0)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    from image_correction.claude_call_ledger import (
        ClaudeCeilingRaiseStaleError,
        ClaudeLedgerError,
        raise_role_ceilings,
    )
    from image_correction.config import ConfigurationError, load_runtime_settings

    try:
        resolved = load_runtime_settings(args.config, args.project_root)
    except ConfigurationError:
        print(json.dumps({"outcome": "refused", "reason": "profile"}))
        return 1
    claude = getattr(resolved.settings, "claude", None)
    if claude is None or claude.ledger.role_ceiling_raise is None:
        print(json.dumps({"outcome": "refused", "reason": "no_raise_declared"}))
        return 1
    if args.apply and not approval_passes(args):
        print(json.dumps({"outcome": "refused", "reason": "approval"}))
        return 1
    try:
        result = raise_role_ceilings(resolved.project_paths, claude.ledger, apply=args.apply)
    except ClaudeCeilingRaiseStaleError:
        print(json.dumps({"outcome": "refused", "reason": "stale"}))
        return 1
    except ClaudeLedgerError:
        print(json.dumps({"outcome": "refused", "reason": "ledger"}))
        return 1
    print(
        json.dumps(
            {
                "outcome": result.outcome,
                "raise_sha256": result.raise_sha256,
                "ceilings": result.ceilings,
                "used": result.used,
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

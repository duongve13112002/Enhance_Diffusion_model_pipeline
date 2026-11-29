"""Close a Claude ledger window (decision 755, C1; default: dry run).

The window is the ``claude.ledger`` block of ``--config`` (a rendered runtime profile). Only that
block is validated, because a closed window's profile may no longer load as a whole (decision 755,
C9: the r6d profiles are evidence only). The profile must be strict UTF-8 YAML and must be inside
``--project-root``. Relative paths use the current working directory.
Without ``--apply`` the ledger is opened read-only and
the script reports the spend it would record. With ``--apply`` one closure row is appended to the
ledger's meta table in one ``BEGIN IMMEDIATE`` transaction; no existing row changes and no ledger
is ever created. Every later reservation on that ledger is refused, and a successor window names
the recorded budget hash and spend in ``claude.ledger.predecessor_window``. No credential, no
network, no provider call.

Exit status: 0 closed, already closed or would close; 1 refused (the reason word is printed).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

# Parser-bound: a rendered runtime profile is well under this size; a larger file is refused.
MAX_PROFILE_BYTES = 4 * 1024 * 1024


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    parser.add_argument("--config", required=True, help="rendered profile naming the window")
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--decision", required=True, help="the authorizing decision number")
    parser.add_argument(
        "--apply", action="store_true", help="append the closure (without it: read-only dry run)"
    )
    return parser


def _ledger_block(config: Path) -> object:
    from image_correction.config import load_profile_yaml

    with config.open("rb") as handle:
        data = handle.read(MAX_PROFILE_BYTES + 1)
    if len(data) > MAX_PROFILE_BYTES:
        raise ValueError("profile too large")
    document = load_profile_yaml(data.decode("utf-8"))
    if not isinstance(document, dict) or not isinstance(document.get("claude"), dict):
        raise ValueError("profile has no claude block")
    return document["claude"].get("ledger")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    from pydantic import ValidationError

    from image_correction.claude_call_ledger import ClaudeLedgerError, close_claude_window
    from image_correction.claude_settings import ClaudeLedgerSettings
    from image_correction.paths import ProjectPaths

    try:
        paths = ProjectPaths(args.project_root.resolve())
        # Preserve the CLI's working directory and let the resolver reject raw traversal.
        candidate = Path.cwd() / args.config
        config = paths.resolve(candidate, approved_directories=None, require_exists=True)
        settings = ClaudeLedgerSettings.model_validate(_ledger_block(config))
    except (OSError, ValueError, ValidationError, yaml.YAMLError):
        print(json.dumps({"outcome": "refused", "reason": "profile"}))
        return 1
    try:
        result = close_claude_window(
            paths, settings, authorizing_decision=args.decision, apply=args.apply
        )
    except ClaudeLedgerError:
        print(json.dumps({"outcome": "refused", "reason": "ledger"}))
        return 1
    print(
        json.dumps(
            {
                "outcome": result.outcome,
                "window": settings.reader_window,
                "budget_sha256": result.budget_sha256,
                "spent": result.spent,
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

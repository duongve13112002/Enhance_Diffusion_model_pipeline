"""Read-only monthly USD read-out of the Claude escalation ledger (decision 297c).

Prints month-to-date spend, today's allowance and the remaining credit as one JSON object.
It reads only the project-local call ledger and the profile; it never loads, prints or logs the
API key and sends no request.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from image_correction.claude_call_ledger import ClaudeCallLedger
from image_correction.config import ResolvedRuntimeSettings, load_runtime_settings


def usd_report(resolved: ResolvedRuntimeSettings) -> dict[str, Any]:
    configured = resolved.settings.claude
    if configured is None:
        raise ValueError("the read-out requires an explicit Claude profile")
    ledger = ClaudeCallLedger(resolved.project_paths, configured.ledger)
    report = ledger.usd_status(configured.escalation.budget).as_record()
    report["pacing"] = configured.escalation.budget.usd.pacing
    report["time_zone"] = configured.escalation.budget.usd.time_zone
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--config", required=True)
    args = parser.parse_args()
    try:
        resolved = load_runtime_settings(args.config, args.project_root)
        report = usd_report(resolved)
    except Exception as error:
        print(json.dumps({"status": "unreadable", "error_type": type(error).__name__}))
        return 1
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

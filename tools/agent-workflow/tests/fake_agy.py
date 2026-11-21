"""Labelled test double only: JSON output, no provider, shell, hooks or sandbox."""

import argparse
import json

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--conversation", required=True)
parser.add_argument("--response", required=True)
parser.add_argument("--status", required=True)
parser.add_argument("--exit-code", type=int, required=True)
args = parser.parse_args()
print(
    json.dumps(
        {
            "status": args.status,
            "response": args.response,
            "conversation_id": args.conversation,
            "denied_actions": [],
        }
    )
)
raise SystemExit(args.exit_code)

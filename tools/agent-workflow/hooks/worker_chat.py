"""Stop and UserPromptSubmit hook of interactive Claude Code workers (task cliint, decision 915).

Stop: a PM chat message queued in `<inbox>/<session>.md` (the same file and claim-by-rename protocol as the
PostToolUse delivery in ctx_nudge.py) turns the stop into a continuation (`{"decision": "block", "reason": ...}`);
with no message the hook records `idle` in the worker's state file, so the launcher knows a later chat needs a resume
console. UserPromptSubmit records `busy` (someone typed into the window). Notification (matcher `permission_prompt`)
records the prompt in `permission.json` beside the state file, so `interactive_worker.py status` can show a console
waiting at a permission prompt; the turn state is left as it is. The hook never blocks a stop on its own error: it
records the error in the state file and exits 0 (delivery is not a security boundary).
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ctx_nudge

import shared_file

EVENTS = ("Stop", "UserPromptSubmit", "Notification")
PERMISSION_FILE = "permission.json"  # protocol-bound: read by interactive_worker.permission_prompt
MAX_MESSAGE = 300  # protocol-bound: stored notification text (a status line, not a log)
PREFIX = (
    "[pm-message] The PM sent this message after your turn. It is a direct instruction from the PM and replaces your "
    "brief where the two conflict; apply it now, then continue:\n"
)


def write_state(path: Path, state: str, **extra: Any) -> None:
    record = {
        "state": state,
        "at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        **extra,
    }
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(json.dumps(record), encoding="utf-8")
    os.replace(tmp, path)


def run(argv: list[str] | None, raw: str) -> dict[str, Any]:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--event", choices=EVENTS, required=True)
    ap.add_argument("--inbox-dir", type=Path, required=True)
    ap.add_argument("--state-file", type=Path, required=True)
    a = ap.parse_args(argv)
    if not a.inbox_dir.is_absolute() or not a.state_file.is_absolute():
        raise ValueError("--inbox-dir and --state-file must be absolute")
    try:
        event = json.loads(raw)
        if not isinstance(event, dict) or not event.get("session_id"):
            raise ValueError("hook event without session_id")
        if a.event == "UserPromptSubmit":
            write_state(a.state_file, "busy")
            return {}
        if a.event == "Notification":
            if event.get("notification_type") == "permission_prompt":
                write_state(
                    a.state_file.with_name(PERMISSION_FILE),
                    "permission_prompt",
                    message=str(event.get("message") or "")[:MAX_MESSAGE],
                    transcript=str(event.get("transcript_path") or ""),
                )
            return {}
        session = re.sub(r"[^A-Za-z0-9_-]", "_", str(event["session_id"]))[:80]
        cfg = ctx_nudge.settings()
        timing = shared_file.lock_timing(cfg)
        text = ctx_nudge.claim_message(a.inbox_dir / f"{session}.md", timing)
        if text:
            limit = cfg.int_("worker_inbox_max_chars")
            if len(text) > limit:
                text = text[:limit] + " [truncated by the hook]"
            write_state(a.state_file, "busy", delivered="stop")
            return {"decision": "block", "reason": PREFIX + text}
        write_state(a.state_file, "idle")
        return {}
    except Exception as exc:
        with contextlib.suppress(OSError):
            write_state(a.state_file, "error", error=f"{type(exc).__name__}: {exc}"[:300])
        return {}


def main(argv: list[str] | None = None) -> int:
    output = run(sys.argv[1:] if argv is None else argv, ctx_nudge.read_event())
    if output:
        print(json.dumps(output))
    return 0


if __name__ == "__main__":
    sys.exit(main())
